import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import check_design  # noqa: E402


def test_every_token_pair_passes_contrast_in_both_themes():
    for name, t in check_design.themes().items():
        for fg, bg, need, what in check_design.PAIRS:
            r = check_design.ratio(t[fg], t[bg])
            assert r >= need, f"{name}: {what} is {r:.2f}:1, needs {need}"


def test_inter_is_bundled():
    fonts = check_design.UI / "fonts"
    assert (fonts / "InterVariable.woff2").stat().st_size > 100_000 and (fonts / "OFL.txt").exists()


def test_colours_live_only_in_the_token_file():
    assert check_design.raw_colours() == {}


def test_settings_saved_at_the_same_moment_do_not_clash(tmp_path, monkeypatch):
    import json
    from concurrent.futures import ThreadPoolExecutor

    from margin import config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    cfg = config.Config()
    with ThreadPoolExecutor(8) as pool:
        for job in [pool.submit(cfg.save) for _ in range(200)]:
            job.result()
    assert json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))["open_width"] == 420


def test_old_pad_width_moves_to_the_new_one(tmp_path, monkeypatch):
    from margin import config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    for saved, wanted in (("380", 420), ("500", 500)):  # the old default moves, a width you chose stays
        (tmp_path / "config.json").write_text('{"open_width": %s, "ntfy_topic": "t"}' % saved, encoding="utf-8")
        assert config.load_config().open_width == wanted
