"""Stand in for importable modules during one block without removing the modules the code under test imports.

`patch.dict(sys.modules, ...)` puts back the whole of `sys.modules`, so it also removes each module first imported
inside the block. The package keeps such a module as an attribute: a later `from . import kit_analysis` gets that copy,
while `patch('generative_driver.analysis_index.NAME')` imports and patches another one, and whether a test passes
depends on which tests ran before it in the same process (test-speed ticket 01, in `.scratch/resolved.md`)."""
import contextlib
import sys


@contextlib.contextmanager
def stand_in_modules(modules):
    """`sys.modules` with `modules` in place while the block runs, each name mapped to a module or to None for one
    that cannot be imported, and only those names put back after it."""
    saved = {name: sys.modules[name] for name in modules if name in sys.modules}
    sys.modules.update(modules)
    try:
        yield
    finally:
        for name in modules:
            if name in saved:
                sys.modules[name] = saved[name]
            else:
                sys.modules.pop(name, None)
