# -*- coding: utf-8 -*-
import os

from app.organize import overlap


def test_nested_and_same_folders_overlap(tmp_path):
    base = str(tmp_path / "Bilder")
    assert overlap.overlaps(base, os.path.join(base, "2012"))
    assert overlap.overlaps(os.path.join(base, "2012"), base)
    assert overlap.same_folder(base, base + os.sep)
    assert not overlap.overlaps(base, base + " Garten")
