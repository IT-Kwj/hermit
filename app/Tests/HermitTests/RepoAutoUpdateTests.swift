import XCTest
@testable import Hermit
@testable import NXCore
import NXModel
@testable import NXLauncher

/// The automatic update when the app opens (RepoStore.autoPull): a clean checkout on main fast-forwards to origin/main,
/// one with local changes is left as it is. A local bare repository stands in for GitHub.
@MainActor final class RepoAutoUpdateTests: IsolatedDefaultsTestCase {
    private var temporary: URL!

    override func setUpWithError() throws {
        guard FileManager.default.isExecutableFile(atPath: "/usr/bin/git") else { throw XCTSkip("git is required for the fixture") }
        temporary = FileManager.default.temporaryDirectory.appendingPathComponent("nxnative-repo-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: temporary, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: temporary)
    }

    @discardableResult private func git(_ args: String..., in dir: URL) throws -> String {
        let r = SystemProcessRunner().runQuiet(["/usr/bin/git", "-C", dir.path] + args, env: SystemGitCheckout.environment())
        guard r.ok else { throw NSError(domain: "git", code: 1, userInfo: [NSLocalizedDescriptionKey: "git \(args.joined(separator: " ")): \(r.out)"]) }
        return r.out.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// origin (bare) with two commits on main, and a checkout of the first: one commit behind
    private func fixture() throws -> URL {
        let origin = temporary.appendingPathComponent("origin.git"), work = temporary.appendingPathComponent("work")
        let checkout = temporary.appendingPathComponent("checkout")
        try FileManager.default.createDirectory(at: origin, withIntermediateDirectories: true)
        try git("init", "--bare", "-b", "main", in: origin)
        try git("clone", origin.path, work.path, in: temporary)
        // what makes it a repository to the launcher: switch2mac.py beside games/ (RepoLayout.isRepo; git keeps no empty folder)
        let marker = work.appendingPathComponent(RepoLayout.buildScript)
        try FileManager.default.createDirectory(at: work.appendingPathComponent("games/a"), withIntermediateDirectories: true)
        try "{}".write(to: work.appendingPathComponent("games/a/game.json"), atomically: true, encoding: .utf8)
        try "one".write(to: marker, atomically: true, encoding: .utf8)
        try git("add", ".", in: work); try git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "one", in: work)
        try git("push", "origin", "HEAD:main", in: work)
        try git("clone", "-b", "main", origin.path, checkout.path, in: temporary)
        try "two".write(to: marker, atomically: true, encoding: .utf8)
        try git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-am", "two", in: work)
        try git("push", "origin", "HEAD:main", in: work)
        return checkout
    }

    @MainActor private func open(_ checkout: URL) -> LauncherStores {
        let mStores = LauncherStores(defaults: testDefaults); let m = mStores.build
        mStores.repo.path = checkout.path
        mStores.repo.autoUpdate = true
        mStores.repo.checkForUpdates(silent: true)   // what the library does when the app opens
        let settled = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in !mStores.repo.busy && mStores.repo.behind != nil && (mStores.repo.autoPulled != nil || !mStores.repo.status.isEmpty) }, object: nil)
        wait(for: [settled], timeout: 20)
        return mStores
    }

    @MainActor func testACleanCheckoutOnMainIsUpdatedWhenTheAppOpens() throws {
        let checkout = try fixture()
        let mStores = open(checkout)
        let m = mStores.build
        XCTAssertEqual(mStores.repo.autoPulled, 1)
        XCTAssertEqual(mStores.repo.behind, 0)
        XCTAssertEqual(try git("log", "-1", "--format=%s", in: checkout), "two")
    }

    @MainActor func testACheckoutWithLocalChangesIsLeftAsItIs() throws {
        let checkout = try fixture()
        try "mine".write(to: checkout.appendingPathComponent(RepoLayout.buildScript), atomically: true, encoding: .utf8)
        let mStores = open(checkout)
        let m = mStores.build
        XCTAssertNil(mStores.repo.autoPulled)
        XCTAssertEqual(mStores.repo.status, m.t("repo.autoSkipped"))
        XCTAssertEqual(try git("log", "-1", "--format=%s", in: checkout), "one")
    }

    // ---- main's commit IDs changed, its files did not ----

    /// origin with "one" on main and a copy of it made as the app makes one (shallow), then `mine` in the copy, then every commit
    /// of origin under another ID (the same files, dates and subjects) and, with `newer`, "two" added on top.
    private func newIDs(newer: Bool = true, mine: (URL) throws -> Void = { _ in }) throws -> URL {
        _ = try fixture()
        let origin = temporary.appendingPathComponent("origin.git"), work = temporary.appendingPathComponent("work")
        let copy = temporary.appendingPathComponent("copy")
        try git("reset", "--hard", "HEAD~1", in: work)
        try "zero".write(to: work.appendingPathComponent("notes"), atomically: true, encoding: .utf8)   // a second commit: the copy really is shallow
        try git("add", ".", in: work); try git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "older update", in: work)
        try git("push", "-f", "origin", "HEAD:main", in: work)
        XCTAssertTrue(SystemGitCheckout().clone(url: "file://" + origin.path, into: copy.path) { _ in })
        XCTAssertEqual(try git("rev-parse", "--is-shallow-repository", in: copy), "true")
        try mine(copy)
        let filter = "GIT_AUTHOR_NAME=new; GIT_AUTHOR_EMAIL=new@new; GIT_COMMITTER_NAME=new; GIT_COMMITTER_EMAIL=new@new; export GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL"
        var env = SystemGitCheckout.environment(); env["FILTER_BRANCH_SQUELCH_WARNING"] = "1"
        let branch = try git("rev-parse", "--abbrev-ref", "HEAD", in: work), before = try git("rev-parse", "HEAD", in: work)
        let r = SystemProcessRunner().runQuiet(["/bin/sh", "-c", "cd \"$1\" && exec /usr/bin/git filter-branch -f --env-filter \"$2\" -- \"$3\"", "sh", work.path, filter, branch], env: env)
        XCTAssertTrue(r.ok, r.out)
        XCTAssertNotEqual(try git("rev-parse", "HEAD", in: work), before, "the commits have other IDs")
        if newer {
            try "two".write(to: work.appendingPathComponent(RepoLayout.buildScript), atomically: true, encoding: .utf8)
            try git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-am", "two", in: work)
        }
        try git("push", "-f", "origin", "HEAD:main", in: work)
        return copy
    }

    @MainActor func testACopyFollowsNewCommitIdsWhenTheAppOpens() throws {
        let copy = try newIDs()
        let keep = copy.appendingPathComponent("work-of-a-build"); try "cache".write(to: keep, atomically: true, encoding: .utf8)
        let stores = open(copy)
        XCTAssertEqual(stores.repo.autoPulled, 1, "only the new commit counts, not the whole history")
        XCTAssertEqual(stores.repo.behind, 0)
        XCTAssertEqual(stores.repo.status, String(format: stores.build.t("repo.autoPulled"), 1))
        XCTAssertEqual(try git("rev-parse", "HEAD", in: copy), try git("rev-parse", "origin/main", in: copy))
        XCTAssertEqual(try git("log", "-1", "--format=%s", in: copy), "two")
        XCTAssertEqual(try git("status", "--porcelain", "--untracked-files=no", in: copy), "")
        XCTAssertEqual(try String(contentsOf: keep, encoding: .utf8), "cache", "untracked files (caches, engines) stay")
    }

    func testACurrentCopyFollowsNewCommitIdsWithNothingToPull() throws {
        let copy = try newIDs(newer: false)
        let old = try git("rev-parse", "HEAD", in: copy), tree = try git("rev-parse", "HEAD^{tree}", in: copy)
        XCTAssertEqual(SystemGitCheckout().behind(copy.path), 0)
        XCTAssertNotEqual(try git("rev-parse", "HEAD", in: copy), old)
        XCTAssertEqual(try git("rev-parse", "HEAD^{tree}", in: copy), tree, "no file changes")
        XCTAssertEqual(SystemGitCheckout().behind(copy.path), 0, "the next check has nothing to do")
    }

    @MainActor func testEditedFilesKeepACopyWhereItIs() throws {
        let copy = try newIDs { try "mine".write(to: $0.appendingPathComponent(RepoLayout.buildScript), atomically: true, encoding: .utf8) }
        let old = try git("rev-parse", "HEAD", in: copy)
        let stores = open(copy)
        XCTAssertNil(stores.repo.autoPulled)
        XCTAssertEqual(stores.repo.status, stores.build.t("repo.autoSkipped"))
        XCTAssertEqual(try git("rev-parse", "HEAD", in: copy), old)
        XCTAssertEqual(try String(contentsOf: copy.appendingPathComponent(RepoLayout.buildScript), encoding: .utf8), "mine")
    }

    /// Someone's own commits that undo each other have exactly an older commit's files: they must not be dropped.
    @MainActor func testOwnCommitsAreNeverDroppedEvenWhenTheirFilesMatch() throws {
        let copy = try newIDs { dir in
            let file = dir.appendingPathComponent("notes")
            for text in ["mine", "zero"] {
                try text.write(to: file, atomically: true, encoding: .utf8)
                try self.git("-c", "user.name=me", "-c", "user.email=me@me", "commit", "-am", "mine: " + text, in: dir)
            }
        }
        let old = try git("rev-parse", "HEAD", in: copy)
        let stores = open(copy)
        XCTAssertNil(stores.repo.autoPulled)
        XCTAssertEqual(stores.repo.status, stores.build.t("repo.pullDiverged"))
        XCTAssertEqual(try git("rev-parse", "HEAD", in: copy), old)
    }

    func testAnotherBranchIsLeftAlone() throws {
        let copy = try newIDs { try self.git("checkout", "-b", "mine", in: $0) }
        let old = try git("rev-parse", "HEAD", in: copy)
        XCTAssertNotNil(SystemGitCheckout().behind(copy.path))
        XCTAssertEqual(try git("rev-parse", "HEAD", in: copy), old)
    }
}
