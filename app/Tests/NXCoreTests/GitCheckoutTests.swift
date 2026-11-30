import XCTest
@testable import NXCore

/// `SystemGitCheckout` over a fake runner: which git commands each flow runs, and what it makes of the answers.
final class GitCheckoutTests: XCTestCase {
    private func checkout(_ fake: FakeProcessRunner, binary: String = "/usr/bin/git") -> SystemGitCheckout {
        SystemGitCheckout(runner: fake, candidates: [binary])
    }

    private func git(_ fake: FakeProcessRunner) -> SystemGitCheckout { checkout(fake, binary: "/usr/bin/true") }   // a file that exists

    func testNoGitMeansNoBinaryAndEveryRunFails() {
        let fake = FakeProcessRunner()
        let none = checkout(fake, binary: "/nonexistent/git")
        XCTAssertNil(none.binary)
        XCTAssertFalse(none.run("/repo", ["status"]).ok)
        XCTAssertNil(none.behind("/repo"))
        XCTAssertFalse(none.clone(url: "u", into: "/d") { _ in })
        XCTAssertTrue(fake.launches.isEmpty, "nothing is started without git")
    }

    func testRunPutsTheDirectoryFirstAndGivesGitTheGuiEnvironment() {
        let fake = FakeProcessRunner()
        _ = git(fake).run("/repo", ["log", "-1"])
        XCTAssertEqual(fake.commands, ["true -C /repo log -1"])
        XCTAssertEqual(fake.launches[0].environment, SystemGitCheckout.environment())
        XCTAssertEqual(SystemGitCheckout.environment()["PATH"], "/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin")
    }

    func testBehindFetchesThenCountsTheCommitsOriginMainHas() {
        let fake = FakeProcessRunner()
        fake.answer = { $0.arguments.contains("rev-list") ? ProcessResult(out: "7\n") : ProcessResult() }
        XCTAssertEqual(git(fake).behind("/repo"), 7)
        XCTAssertEqual(fake.commands, ["true -C /repo fetch origin main", "true -C /repo merge-base --is-ancestor HEAD origin/main",
                                       "true -C /repo rev-list --count HEAD..origin/main"], "a copy that main still has is only counted")
    }

    func testBehindIsNilWhenTheFetchFailsAndItCountsNothingThen() {
        let fake = FakeProcessRunner()
        fake.answer = { _ in ProcessResult(status: 128, out: "could not resolve host") }
        XCTAssertNil(git(fake).behind("/repo"))
        XCTAssertEqual(fake.commands.count, 1)
    }

    func testBehindIsNilWhenTheCountIsNotANumber() {
        let fake = FakeProcessRunner()
        fake.answer = { $0.arguments.contains("rev-list") ? ProcessResult(out: "fatal") : ProcessResult() }
        XCTAssertNil(git(fake).behind("/repo"))
    }

    func testTheSameCommitIsTheOneWithTheSameFilesDatesAndSubject() {
        let head = "tree1\t100\t200\tA subject\twith a tab\n"
        XCTAssertEqual(GitRules.sameCommit(head: head, main: "new2\ttree2\t101\t201\tOther\nnew1\ttree1\t100\t200\tA subject\twith a tab\n"), "new1")
        for other in ["treeX\t100\t200\tA subject\twith a tab", "tree1\t999\t200\tA subject\twith a tab",
                      "tree1\t100\t999\tA subject\twith a tab", "tree1\t100\t200\tAnother subject"] {
            XCTAssertNil(GitRules.sameCommit(head: head, main: "c\t" + other + "\n"), other)
        }
        let line = "\ttree1\t100\t200\tA subject\twith a tab\n"
        XCTAssertNil(GitRules.sameCommit(head: head, main: "c1" + line + "c2" + line), "two that fit are not certain")
        XCTAssertNil(GitRules.sameCommit(head: "", main: "c\t\n"), "no answer from git")
        XCTAssertNil(GitRules.sameCommit(head: "fatal: bad object\n", main: "c\tfatal: bad object\n"))
    }

    /// A check of a copy whose commit main no longer has: `ancestor` is what git answers, `moved` what was reset to.
    private func check(ancestor: Int32, branch: String = "main\n", status: String = "", head: String = "t\t1\t2\ts\n") -> (count: Int?, moved: String?) {
        let fake = FakeProcessRunner()
        fake.answer = { l in
            let a = l.arguments
            if a.contains("merge-base") { return ProcessResult(status: ancestor) }
            if a.contains("rev-parse") { return ProcessResult(out: branch) }
            if a.contains("status") { return ProcessResult(out: status) }
            if a.contains("-1") { return ProcessResult(out: head) }
            if a.contains("log") { return ProcessResult(out: "new2\tt2\t3\t4\tnewer\nnew1\tt\t1\t2\ts\n") }
            if a.contains("rev-list") { return ProcessResult(out: "1\n") }
            return ProcessResult()
        }
        let count = git(fake).behind("/repo")
        return (count, fake.commands.first { $0.contains(" reset ") })
    }

    func testACheckMovesACleanCopyToItsCommitsIdOnMainAndThenCounts() {
        let r = check(ancestor: 1)
        XCTAssertEqual(r.moved, "true -C /repo reset -q --keep new1")
        XCTAssertEqual(r.count, 1)
    }

    func testACheckNeverMovesACopyItIsNotSureOf() {
        XCTAssertNil(check(ancestor: 0).moved, "main still has it")
        XCTAssertNil(check(ancestor: 128).moved, "git cannot tell")
        XCTAssertNil(check(ancestor: 1, branch: "mine\n").moved, "another branch")
        XCTAssertNil(check(ancestor: 1, branch: "HEAD\n").moved, "no branch")
        XCTAssertNil(check(ancestor: 1, status: " M hermit.py\n").moved, "edited files")
        XCTAssertNil(check(ancestor: 1, head: "t\t1\t9\ts\n").moved, "a commit of its own")
        XCTAssertEqual(check(ancestor: 1, status: " M hermit.py\n").count, 1, "it is still counted")
    }

    func testPullIsAFastForwardOnlyOfOriginMain() {
        let fake = FakeProcessRunner()
        fake.answer = { _ in ProcessResult(status: 1, out: "Not possible to fast-forward") }
        let r = git(fake).pull("/repo")
        XCTAssertFalse(r.ok)
        XCTAssertEqual(r.out, "Not possible to fast-forward")
        XCTAssertEqual(fake.commands, ["true -C /repo pull --ff-only origin main"])
    }

    func testAutoPullPullsOnlyAMainWithNoChangesToTrackedFiles() {
        func run(branch: String, status: String) -> (pulled: ProcessResult?, commands: [String]) {
            let fake = FakeProcessRunner()
            fake.answer = { l in
                if l.arguments.contains("rev-parse") { return ProcessResult(out: branch) }
                if l.arguments.contains("status") { return ProcessResult(out: status) }
                return ProcessResult(out: "Fast-forward")
            }
            return (git(fake).autoPull("/repo"), fake.commands)
        }
        let clean = run(branch: "main\n", status: "")
        XCTAssertEqual(clean.pulled?.out, "Fast-forward")
        XCTAssertEqual(clean.commands.last, "true -C /repo pull --ff-only origin main")
        XCTAssertNil(run(branch: "device-install\n", status: "").pulled)
        XCTAssertNil(run(branch: "main\n", status: " M scripts/build.py\n").pulled)
        XCTAssertEqual(run(branch: "device-install\n", status: "").commands.count, 2, "a refused checkout is not pulled")
    }

    func testAutoPullDoesNotPullWhenGitCannotTellTheBranch() {
        let fake = FakeProcessRunner()
        fake.answer = { _ in ProcessResult(status: 128) }
        XCTAssertNil(git(fake).autoPull("/repo"))
        XCTAssertFalse(fake.commands.contains { $0.contains("pull") })
    }

    func testCloneIsShallowSingleBranchAndStreamsItsProgress() {
        let fake = FakeProcessRunner()
        fake.lines = ["Receiving objects: 50%"]
        let lines = NSMutableArray()
        let ok = git(fake).clone(url: "https://example.test/repo.git", into: "/dest") { lines.add($0) }
        XCTAssertTrue(ok)
        XCTAssertEqual(lines as? [String], ["Receiving objects: 50%"])
        XCTAssertEqual(fake.commands, ["true clone --depth 1 --single-branch --progress https://example.test/repo.git /dest"])
        fake.streamOK = false
        XCTAssertFalse(git(fake).clone(url: "u", into: "/d") { _ in })
    }

    func testAdoptionRunsInitRemoteFetchThenRecordsTheCopyAndChecksOutMain() throws {
        let dir = try temporaryFolder()
        try "kept".write(toFile: dir + "/a.txt", atomically: true, encoding: .utf8)
        let fake = FakeProcessRunner()
        fake.answer = { $0.arguments.contains("ls-tree") ? ProcessResult(out: "a.txt\0b.txt\0") : ProcessResult() }
        let r = git(fake).adopt(dir, remote: "https://example.test/repo.git", branch: "zip-copy-2026-11-01")
        XCTAssertTrue(r.ok)
        XCTAssertTrue(r.log.contains("$ git init"))
        let subcommands = fake.launches.map { l -> String in
            // after `-C dir`, skipping the identity options of the commit
            let rest = Array(l.arguments.dropFirst(2))
            return rest.first == "-c" ? "commit" : rest[0]
        }
        XCTAssertEqual(subcommands, ["init", "remote", "fetch", "ls-tree", "symbolic-ref", "add", "commit", "checkout", "branch"])
        XCTAssertTrue(fake.commands.contains("true -C \(dir) symbolic-ref HEAD refs/heads/zip-copy-2026-11-01"))
        XCTAssertTrue(fake.commands.contains("true -C \(dir) checkout -f -B main origin/main"))
    }

    func testAFailedFetchStopsTheAdoptionAndRemovesTheGitFolderItMade() throws {
        let dir = try temporaryFolder()
        let fake = FakeProcessRunner()
        fake.answer = { l in
            if l.arguments.contains("init") { try? FileManager.default.createDirectory(atPath: dir + "/.git", withIntermediateDirectories: true) }
            return l.arguments.contains("fetch") ? ProcessResult(status: 128, out: "could not resolve host") : ProcessResult()
        }
        let r = git(fake).adopt(dir, remote: "https://example.test/repo.git", branch: "zip-copy-2026-11-01")
        XCTAssertFalse(r.ok)
        XCTAssertTrue(r.log.contains("could not resolve host"))
        XCTAssertFalse(FileManager.default.fileExists(atPath: dir + "/.git"), "the copy must not count as a checkout after a failed adoption")
        XCTAssertFalse(fake.commands.contains { $0.contains(" checkout ") }, "nothing in the folder changes before the fetch has worked")
    }

    // MARK: Pure decisions

    func testAutoPullIsAllowedOnlyOnMainWithoutChanges() {
        XCTAssertTrue(GitRules.autoPullAllowed(branch: "main\n", status: ""))
        XCTAssertFalse(GitRules.autoPullAllowed(branch: "device-install", status: ""))
        XCTAssertFalse(GitRules.autoPullAllowed(branch: "main", status: " M scripts/build_ipa_from_nsp.py\n"))
        XCTAssertFalse(GitRules.autoPullAllowed(branch: "HEAD", status: ""), "a detached HEAD is not main")
    }

    func testTheZipCopyBranchCarriesTheDate() {
        let date = Calendar(identifier: .gregorian).date(from: DateComponents(year: 2026, month: 11, day: 1, hour: 12))!
        XCTAssertEqual(GitRules.zipCopyBranch(date: date), "zip-copy-2026-11-01")
    }

    func testAZipCopyIsAdoptedOnlyWhenNothingElseRunsAndTheAutomaticUpdateIsOn() {
        func decide(isRepo: Bool = true, isGit: Bool = false, running: Bool = false, busy: Bool = false, auto: Bool = true) -> GitRules.ZipAdoption {
            GitRules.zipAdoption(isRepo: isRepo, isGit: isGit, buildRunning: running, repoBusy: busy, autoUpdate: auto)
        }
        XCTAssertEqual(decide(), .adopt)
        XCTAssertEqual(decide(isGit: true), .notNeeded)
        XCTAssertEqual(decide(isRepo: false), .notNeeded)
        XCTAssertEqual(decide(running: true), .waitsForBuild)
        XCTAssertEqual(decide(busy: true), .waitsForBuild)
        XCTAssertEqual(decide(auto: false), .autoUpdateOff)
        XCTAssertEqual(decide(running: true, auto: false), .waitsForBuild)
    }

    private func temporaryFolder() throws -> String {
        let url = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("gitcheckout-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: url) }
        return url.path
    }
}
