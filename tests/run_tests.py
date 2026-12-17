"""標準ライブラリだけでテストを走らせるランナー。

このキットは Python 標準ライブラリのみ (外部 pip 取得・ネット送信をしない方針)。
pytest が入っていれば `python -m pytest` でも動く。ここでは pytest 互換の最小シム (pytest.raises) を注入し、
test_*.py の test_* 関数を実行する。引数 tmp_path を取る試験には一時ディレクトリ (pathlib.Path) を渡す。

使い方: python tests/run_tests.py            (Windows では PYTHONUTF8=1 を推奨)
        python tests/run_tests.py -k metrics (名前に metrics を含むものだけ)
"""
import contextlib
import importlib.util
import inspect
import os
import pathlib
import shutil
import sys
import tempfile
import time
import traceback
import types

HERE = os.path.dirname(os.path.abspath(__file__))
KIT_ROOT = os.path.dirname(HERE)
if KIT_ROOT not in sys.path:
    sys.path.insert(0, KIT_ROOT)


def _install_pytest_shim():
    if "pytest" in sys.modules:
        return
    try:
        import pytest  # noqa: F401  (本物があればそれを使う)
        return
    except ImportError:
        pass
    shim = types.ModuleType("pytest")

    @contextlib.contextmanager
    def raises(exc, *args, **kwargs):
        caught = {}
        try:
            yield caught
        except exc as e:
            caught["value"] = e
            return
        raise AssertionError(f"expected exception {exc} was not raised")

    shim.raises = raises
    sys.modules["pytest"] = shim


def _load_module(path):
    name = "testmod_" + os.path.splitext(os.path.basename(path))[0]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    pat = argv[argv.index("-k") + 1] if "-k" in argv else ""
    _install_pytest_shim()
    files = sorted(f for f in os.listdir(HERE) if f.startswith("test_") and f.endswith(".py"))
    passed = failed = 0
    t0 = time.time()
    for f in files:
        mod = _load_module(os.path.join(HERE, f))
        for attr in sorted(dir(mod)):
            if not attr.startswith("test_") or (pat and pat not in f + "::" + attr):
                continue
            fn = getattr(mod, attr)
            if not callable(fn):
                continue
            tmp = None
            try:
                kwargs = {}
                if "tmp_path" in inspect.signature(fn).parameters:
                    tmp = tempfile.mkdtemp(prefix="evo_test_")
                    kwargs["tmp_path"] = pathlib.Path(tmp)
                fn(**kwargs)
                passed += 1
                print(f"PASS {f}::{attr}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"FAIL {f}::{attr}: {e}")
                traceback.print_exc()
            finally:
                if tmp:
                    shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n==== {passed} passed, {failed} failed ({time.time() - t0:.1f}s) ====")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
