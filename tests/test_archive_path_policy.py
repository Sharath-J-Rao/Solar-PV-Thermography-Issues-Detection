"""Check shared ZIP filename rules for both inference modes."""
from pathlib import Path  # Compare against the local operating system's paths.
from thermoai.inference_paths import _clean_archive_member_relpath as clean  # Use the real filter.


def test_only_relative_archive_files():  # Never convert a rooted entry into an ordinary file.
    for name in ("/flight/a.jpg", r"\flight\a.jpg", r"\\server\share\a.tif", "a.tif/"):  # Invalid file names.
        assert clean(name) is None  # Reject the entry before extraction.
    assert clean(r"flight\row A\a.jpg") == Path("flight/row A/a.jpg")  # Keep Windows subfolders.
    assert clean("site/ortho.tif") == Path("site/ortho.tif")  # Keep nested orthomosaics.
