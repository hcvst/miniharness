import pytest

from miniharness import tools


@pytest.fixture(autouse=True)
def cwd(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(tools, "CWD", work)
    return work


def test_read_numbers_offset_limit(cwd):
    (cwd / "f.txt").write_text("a\nb\nc\nd\n")
    assert tools.read("f.txt") == "     1\ta\n     2\tb\n     3\tc\n     4\td"
    out = tools.read("f.txt", offset=2, limit=2)
    assert out == "     2\tb\n     3\tc\n… (file has 4 lines)"


def test_read_directory_errors(cwd):
    assert "directory" in tools.run_tool("read", {"path": "."})


def test_write_creates_parents(cwd):
    assert tools.write("a/b/c.txt", "x\ny\n") == "Wrote 2 lines to a/b/c.txt"
    assert (cwd / "a/b/c.txt").read_text() == "x\ny\n"


def test_edit_uniqueness(cwd):
    (cwd / "f.py").write_text("x = 1\nx = 1\ny = 2\n")
    assert "not found" in tools.run_tool("edit", {"path": "f.py", "old_string": "z", "new_string": "q"})
    r = tools.run_tool("edit", {"path": "f.py", "old_string": "x = 1", "new_string": "q"})
    assert "2 times" in r and "unique" in r
    assert tools.run_tool("edit", {"path": "f.py", "old_string": "y = 2", "new_string": "y = 3"}) == "Edited f.py"
    assert (cwd / "f.py").read_text() == "x = 1\nx = 1\ny = 3\n"


@pytest.mark.parametrize("tool,args", [
    ("read", {"path": "../outside.txt"}),
    ("write", {"path": "/tmp/x", "content": "x"}),
    ("edit", {"path": "../outside.txt", "old_string": "a", "new_string": "b"}),
    ("read", {"path": "link/secret"}),
])
def test_confinement(cwd, tool, args):
    (cwd.parent / "outside.txt").write_text("a")
    (cwd.parent / "secret").write_text("s")
    (cwd / "link").symlink_to(cwd.parent)
    assert tools.run_tool(tool, args) == "Error: path is outside the working directory"


def test_truncate():
    s = "a" * 20_000 + "b" * 20_000
    t = tools.truncate(s)
    assert t.startswith("a" * 15_000) and t.endswith("b" * 15_000)
    assert "[truncated 10000 chars]" in t
    assert tools.truncate("short") == "short"


def test_bash_output(cwd):
    r = tools.bash("echo hi; echo err >&2; exit 3")
    assert r == "exit code: 3\n--- stdout ---\nhi\n--- stderr ---\nerr"
    assert tools.bash("true") == "exit code: 0"


def test_bash_timeout():
    r = tools.bash("echo start; sleep 5", timeout=1)
    assert "start" in r and r.endswith("Timed out after 1 s")


def test_unknown_tool_and_bad_args():
    assert tools.run_tool("nope", {}).startswith("Error: unknown tool")
    assert tools.run_tool("read", {"bogus": 1}).startswith("Error:")


def test_preview(cwd):
    (cwd / "f.txt").write_text("hello\n")
    assert tools.preview("write", {"path": "f.txt", "content": "x"}).startswith("Overwrite f.txt")
    assert tools.preview("write", {"path": "g.txt", "content": "x"}).startswith("Create g.txt")
    d = tools.preview("edit", {"path": "f.txt", "old_string": "hello", "new_string": "bye"})
    assert "-hello" in d and "+bye" in d
    assert "sleep 1" in tools.preview("bash", {"command": "sleep 1"})
