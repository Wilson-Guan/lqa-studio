import tkinter as tk
from unittest.mock import Mock

import pytest


@pytest.mark.parametrize("wrapped", (False, True), ids=("direct", "wrapped"))
@pytest.mark.parametrize("outcome", ("transient", "persistent", "missing", "unrelated"))
def test_tk_message_catalog_read_failure(make_tk_root, tmp_path, monkeypatch, wrapped, outcome):
    library = tmp_path / "tk8.6"
    catalog_dir = library if outcome == "unrelated" else library / "msgs"
    catalog_dir.mkdir(parents=True)
    catalog = catalog_dir / "en.msg"
    if outcome != "missing":
        catalog.touch()
    message = f'couldn\'t read file "{catalog.as_posix()}": no such file or directory'
    if wrapped:
        launcher = library / "tk.tcl"
        launcher.touch()
        message = (f"Can't find a usable tk.tcl in the following directories:\n"
                   f"{library.as_posix()}\n\n"
                   f"{launcher.as_posix()}: {message}\n{message}")
    error = tk.TclError(message)
    repeated = tk.TclError(message)
    recovered_root = object()
    factory = Mock(side_effect=[error, repeated if outcome == "persistent" else recovered_root])
    monkeypatch.setattr(tk, "Tk", factory)

    if outcome == "transient":
        with pytest.warns(RuntimeWarning, match="retrying once"):
            assert make_tk_root() is recovered_root
        assert factory.call_count == 2
    elif outcome == "persistent":
        with pytest.warns(RuntimeWarning, match="retrying once"), pytest.raises(tk.TclError) as failure:
            make_tk_root()
        assert failure.value is repeated
        assert factory.call_count == 2
    else:
        with pytest.raises(tk.TclError) as failure:
            make_tk_root()
        assert failure.value is error
        assert factory.call_count == 1
