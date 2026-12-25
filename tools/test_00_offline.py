"""First-imported test bootstrap: accidental network access is blocked.

Discovery imports this module before every other ``test_*`` module. Standalone
test modules should import ``test_00_offline`` before importing game drivers.

These in-process monkeypatches are accidental-access protection, not
adversarial or OS-level network denial. Determined code can reload modules or
use OS APIs directly. No OS sandbox is claimed. Isolated subprocess tests check
fresh-import behavior only; they do not add an OS security boundary.
"""
import ast
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
import urllib.request

os.environ["MCP_URL"] = "http://offline.invalid/mcp"
os.environ["MCP_SESSION_FILE"] = "/tmp/white-offline-tests-no-session"
sys.path.insert(0, str(Path(__file__).parent))

import mcp_client as _mc  # noqa: E402


def _blocked(*_args, **_kwargs):
    raise RuntimeError("OFFLINE_TEST_BOOTSTRAP: network access is disabled")


_mc.URL = "http://offline.invalid/mcp"
_mc.SESSION_FILE = "/tmp/white-offline-tests-no-session"
_mc._post = _blocked
urllib.request.urlopen = _blocked
socket.create_connection = _blocked
socket.socketpair = _blocked
socket.getaddrinfo = _blocked
socket.gethostbyname = _blocked
socket.gethostbyname_ex = _blocked
socket.gethostbyaddr = _blocked
socket.getnameinfo = _blocked


class _OfflineSocket:
    """Dummy socket with no real socket base and no OS socket construction."""

    def __init__(self, *_args, **_kwargs):
        # Deliberately do not call super().__init__ or create a real socket.
        pass

    def bind(self, *_args, **_kwargs):
        _blocked()

    def listen(self, *_args, **_kwargs):
        _blocked()

    def connect(self, *_args, **_kwargs):
        _blocked()

    def connect_ex(self, *_args, **_kwargs):
        _blocked()

    def send(self, *_args, **_kwargs):
        _blocked()

    def sendall(self, *_args, **_kwargs):
        _blocked()

    def sendto(self, *_args, **_kwargs):
        _blocked()

    def sendmsg(self, *_args, **_kwargs):
        _blocked()

    def recv(self, *_args, **_kwargs):
        _blocked()

    def recv_into(self, *_args, **_kwargs):
        _blocked()

    def recvfrom(self, *_args, **_kwargs):
        _blocked()

    def recvfrom_into(self, *_args, **_kwargs):
        _blocked()

    def recvmsg(self, *_args, **_kwargs):
        _blocked()

    def recvmsg_into(self, *_args, **_kwargs):
        _blocked()

    def close(self):
        return None

    def __getattr__(self, _name):
        _blocked()


socket.socket = _OfflineSocket

TOOLS_DIR = Path(__file__).parent


def _stdlib_roots():
    roots = set(sys.builtin_module_names)
    stdlib = Path(os.__file__).parent
    try:
        children = list(stdlib.iterdir())
    except OSError:
        children = []
    for path in children:
        if path.suffix == ".py":
            roots.add(path.stem)
        elif path.is_dir() and (path / "__init__.py").exists():
            roots.add(path.name)
    dynamic = stdlib / "lib-dynload"
    if dynamic.is_dir():
        for path in dynamic.glob("*.so"):
            roots.add(path.name.split(".")[0])
    return roots


_PROJECT_ROOTS = {
    path.stem for path in TOOLS_DIR.glob("*.py")
} | {
    path.stem for path in (TOOLS_DIR / "agent").glob("*.py")
}
_PROJECT_ROOTS -= _stdlib_roots()
_PROJECT_ROOTS |= {"tools", "harness"}


def _top_level_imports(tree):
    """Yield imports in module control flow, excluding function/class bodies."""
    def walk(node):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.stmt, ast.ExceptHandler)):
                yield from walk(child)

    for statement in tree.body:
        yield from walk(statement)


def _is_project_import(node):
    if isinstance(node, ast.ImportFrom) and node.level:
        return True
    if isinstance(node, ast.Import):
        names = [alias.name for alias in node.names]
    else:
        names = [node.module or ""]
    return any(name.split(".")[0] in _PROJECT_ROOTS for name in names)


def _is_bootstrap_import(node):
    return (isinstance(node, ast.Import) and len(node.names) == 1
            and node.names[0].name == "test_00_offline")


def _import_order_error(path):
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, UnicodeError) as exc:
        return "%s: cannot parse for import-order validation: %s" % (path.name, exc)
    first = next((node for node in _top_level_imports(tree) if _is_project_import(node)), None)
    if first is None:
        return "%s: missing top-level import test_00_offline" % path.name
    if not _is_bootstrap_import(first):
        return "%s:%s: first project import must be import test_00_offline" % (
            path.name, first.lineno,
        )
    return None


class OfflineBootstrapTests(unittest.TestCase):
    def test_mcp_and_urllib_are_hard_blocked(self):
        self.assertEqual(_mc.URL, "http://offline.invalid/mcp")
        with self.assertRaisesRegex(RuntimeError, "OFFLINE_TEST_BOOTSTRAP"):
            _mc._post({})
        with self.assertRaisesRegex(RuntimeError, "OFFLINE_TEST_BOOTSTRAP"):
            urllib.request.urlopen("http://offline.invalid/mcp")

    def test_dns_listeners_and_environment_mutation_are_blocked(self):
        calls = (
            (socket.getaddrinfo, ("localhost", 80)),
            (socket.gethostbyname, ("localhost",)),
            (socket.gethostbyname_ex, ("localhost",)),
            (socket.gethostbyaddr, ("127.0.0.1",)),
            (socket.getnameinfo, (("127.0.0.1", 80), 0)),
            (socket.create_connection, (("127.0.0.1", 3333),)),
            (socket.socketpair, ()),
        )
        for function, args in calls:
            with self.subTest(function=function.__name__):
                with self.assertRaisesRegex(RuntimeError, "OFFLINE_TEST_BOOTSTRAP"):
                    function(*args)
        sock = socket.socket()
        try:
            for name, args in (("bind", (("127.0.0.1", 0),)), ("listen", (1,)),
                               ("connect", (("127.0.0.1", 3333),)),
                               ("send", (b"x",)), ("recv", (1,))):
                with self.subTest(socket_method=name):
                    with self.assertRaisesRegex(RuntimeError, "OFFLINE_TEST_BOOTSTRAP"):
                        getattr(sock, name)(*args)
        finally:
            sock.close()
        previous = os.environ["MCP_URL"]
        try:
            os.environ["MCP_URL"] = "http://127.0.0.1:3333/mcp"
            self.assertEqual(_mc.URL, "http://offline.invalid/mcp")
            with self.assertRaisesRegex(RuntimeError, "OFFLINE_TEST_BOOTSTRAP"):
                _mc._post({})
        finally:
            os.environ["MCP_URL"] = previous

    def test_socket_wrapper_has_no_real_socket_base(self):
        self.assertIs(socket.socket.__base__, object)
        sock = socket.socket()
        self.assertIsInstance(sock, _OfflineSocket)
        self.assertNotIsInstance(sock, socket._socket.socket)
        sock.close()

    def test_every_test_module_uses_bootstrap_and_offline_endpoints(self):
        for path in TOOLS_DIR.glob("test_*.py"):
            if path.name == "test_00_offline.py":
                continue
            with self.subTest(module=path.name):
                error = _import_order_error(path)
                self.assertIsNone(error, error)
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("127.0.0.1:3333", text)
                self.assertNotIn("127.0.0.1:3334", text)
                self.assertNotIn("127.0.0.1:3335", text)

    def test_ast_import_order_rejects_substring_and_early_import_tricks(self):
        cases = {
            "substring only": '"""import test_00_offline"""\nimport mcp_client\n',
            "driver first": "import mcp_client\nimport test_00_offline\n",
            "nested driver first": "if True:\n    import mcp_client\nimport test_00_offline\n",
            "combined imports": "import test_00_offline, mcp_client\n",
            "relative driver first": "from . import mcp_client\nimport test_00_offline\n",
        }
        with tempfile.TemporaryDirectory() as temp:
            for name, text in cases.items():
                with self.subTest(name=name):
                    path = Path(temp) / (name.replace(" ", "_") + ".py")
                    path.write_text(text, encoding="utf-8")
                    self.assertIsNotNone(_import_order_error(path))

    def test_ast_import_order_accepts_stdlib_and_function_local_imports(self):
        cases = (
            "import os\nimport test_00_offline\nimport mcp_client\n",
            "def load():\n    import mcp_client\nimport test_00_offline\n",
        )
        with tempfile.TemporaryDirectory() as temp:
            for index, text in enumerate(cases):
                with self.subTest(index=index):
                    path = Path(temp) / ("valid_%d.py" % index)
                    path.write_text(text, encoding="utf-8")
                    self.assertIsNone(_import_order_error(path))

    def _run_isolated(self, code):
        with tempfile.TemporaryDirectory() as temp:
            return subprocess.run(
                [sys.executable, "-I", "-c", code],
                cwd=temp,
                env={"PATH": "", "HOME": temp, "LANG": "C", "LC_ALL": "C"},
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=10,
                check=False,
            )

    def test_standalone_bootstrap_import_is_fresh_and_blocked(self):
        code = (
            "import sys\n"
            "sys.path.insert(0, %r)\n" % str(TOOLS_DIR) +
            "import test_00_offline\n"
            "import mcp_client\n"
            "assert mcp_client.URL == 'http://offline.invalid/mcp'\n"
            "assert mcp_client._post.__module__ == 'test_00_offline'\n"
            "try:\n"
            "    mcp_client._post({})\n"
            "except RuntimeError as exc:\n"
            "    assert 'OFFLINE_TEST_BOOTSTRAP' in str(exc)\n"
            "else:\n"
            "    raise AssertionError('MCP post was not blocked')\n"
            "print('STANDALONE_BOOTSTRAP_OK')\n"
        )
        result = self._run_isolated(code)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("STANDALONE_BOOTSTRAP_OK", result.stdout)

    def test_standalone_socket_import_has_no_real_base(self):
        code = (
            "import sys\n"
            "sys.path.insert(0, %r)\n" % str(TOOLS_DIR) +
            "import test_00_offline\n"
            "import socket\n"
            "assert socket.socket.__base__ is object\n"
            "dummy = socket.socket()\n"
            "assert type(dummy).__module__ == 'test_00_offline'\n"
            "dummy.close()\n"
            "print('STANDALONE_SOCKET_OK')\n"
        )
        result = self._run_isolated(code)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("STANDALONE_SOCKET_OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
