"""
模型掃描／把關測試（Spec 2026-11-21 兩頁新增）：
- config.list_pymss_models：pymss 根目錄的 catalog 配對（任意深度 ckpt+同名 yaml）
  與 custom/<資料夾>/ 自訂配對；缺_yaml/缺_ckpt 不入列；結果按 name 排序。
- MSST YAML 的 !!python/tuple 標籤要用寬容 loader 才讀得起來；
  stems＝training.instruments；model_type：use_pope→bs_roformer、num_bands→mel_band_roformer。
- resolve_anima_models：與 resolve_model_names 同款把關——非管理員/髒值退回 DEFAULT_ANIMA_*，
  LoRA 則依「預設存在→預設 / 否則第一筆 / 空清單→空字串」退回。
- 第二輪（400 修正）：對上 pymss 官方條目時 name 換成 comfy-mss 列舉顯示名
  "[分類/子分類] 檔名.ckpt"、stems 改用條目 target_stem；pymss_expected_missing
  對照就緒清單（裸名／顯示名都算有）。掃描測試一律 monkeypatch 假索引，
  不依賴 venv 裡真的裝了 pymss。
"""
import os
from types import SimpleNamespace

import pytest

import config


def _write(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"PK\x03\x04fake-ckpt" if path.suffix in (".ckpt", ".pth", ".safetensors") else text.encode("utf-8"))


CATALOG_YAML = """
audio:
  num_bands: 60
model:
  num_bands: 60
training:
  instruments: [Vocals, Instrumental]
  shifts: !!python/tuple [0, 1]
"""

POPE_YAML = """
model:
  use_pope: true
  dim: 1024
training:
  instruments: [vocals, other]
"""

BARE_YAML = """
training:
  instruments: [guitar]
"""


class TestListPymssModels:
    @pytest.fixture(autouse=True)
    def _no_pymss_index(self, monkeypatch):
        """純檔案掃描語意：假索引＝查無條目 → 名字維持檔案主幹名。"""
        monkeypatch.setattr(config, "_pymss_catalog_index", lambda: {})

    def _root(self, tmp_path):
        root = tmp_path / "pymss"
        _write(root / "vocal/vocal_instrumental_dual/becruily_deux.ckpt")
        _write(root / "vocal/vocal_instrumental_dual/becruily_deux.yaml", CATALOG_YAML)
        _write(root / "custom/bs_polarformer/model_bs_polarformer_float16.ckpt")
        _write(root / "custom/bs_polarformer/config_best_loss.yaml", POPE_YAML)
        return root

    def test_catalog_and_custom_pairs_found_sorted(self, tmp_path):
        root = self._root(tmp_path)
        models = config.list_pymss_models(str(root))
        assert [m["name"] for m in models] == ["becruily_deux", "bs_polarformer"]
        by_name = {m["name"]: m for m in models}
        cat, cust = by_name["becruily_deux"], by_name["bs_polarformer"]
        assert cat["kind"] == "catalog" and cust["kind"] == "custom"
        assert cat["primary_category"] == "" and cat["secondary_category"] == ""
        assert cust["primary_category"] == "custom" and cust["secondary_category"] == ""
        assert cat["stems"] == ["Vocals", "Instrumental"]  # !!python/tuple 沒炸掉整份 YAML
        assert cat["model_type"] == "mel_band_roformer"    # model.num_bands
        assert cust["stems"] == ["vocals", "other"]
        assert cust["model_type"] == "bs_roformer"         # use_pope 先判（PolarFormer 走 bs_roformer）

    def test_incomplete_pairs_skipped(self, tmp_path):
        root = self._root(tmp_path)
        _write(root / "vocal/no_yaml_model.ckpt")                 # 缺 yaml
        _write(root / "vocal/only_yaml.yaml", BARE_YAML)          # 缺 ckpt
        _write(root / "custom/half_only/model.safetensors")       # custom 缺 yaml
        names = [m["name"] for m in config.list_pymss_models(str(root))]
        assert names == ["becruily_deux", "bs_polarformer"]

    def test_custom_yaml_not_paired_as_catalog(self, tmp_path):
        """custom/ 裡的 yaml 不能跟外層同名 ckpt 亂配（custom 只走自己那條路）。"""
        root = self._root(tmp_path)
        _write(root / "bs_polarformer.ckpt")  # 根目錄同名 ckpt，但 yaml 只在 custom/ 內
        names = [m["name"] for m in config.list_pymss_models(str(root))]
        assert "bs_polarformer" in names  # 來自 custom 配對
        assert len([n for n in names if n == "bs_polarformer"]) == 1

    def test_missing_root_returns_empty(self, tmp_path):
        assert config.list_pymss_models(str(tmp_path / "nope")) == []

    def test_broken_yaml_still_lists_model_with_auto(self, tmp_path):
        root = tmp_path / "p"
        _write(root / "x.ckpt")
        _write(root / "x.yaml", "{{{ not yaml :")
        models = config.list_pymss_models(str(root))
        assert len(models) == 1
        assert models[0]["stems"] == []
        assert models[0]["model_type"] == "auto"  # 讀不到設定→交給 pymss auto


def _fake_entry(name, relpath, primary="vocal", secondary=None, target_stem=None, aliases=()):
    return SimpleNamespace(name=name, relpath=relpath, primary_category=primary,
                           secondary_category=secondary, target_stem=target_stem, aliases=aliases)


def _index_of(*entries):
    """重組 config._pymss_catalog_index 的鍵規則（name/relpath/别名，normcase）。"""
    idx = {}
    for e in entries:
        rel = str(e.relpath).replace("\\", "/").lstrip("/")
        keys = {str(e.name).lower(), rel.lower(), rel.replace("/", os.sep).lower()}
        keys.update(str(a).lower() for a in (e.aliases or ()))
        for k in keys:
            if k:
                idx[os.path.normcase(k)] = e
    return idx


class TestPymssDisplayNames:
    """對上 pymss 官方條目 → 名字換成 comfy-mss 列舉顯示名（400 修正的核心）。"""

    def test_catalog_name_uses_comfy_display_name_and_entry_stems(self, tmp_path, monkeypatch):
        entry = _fake_entry("becruily_deux.ckpt", "vocal/vocal_instrumental_dual/becruily_deux.ckpt",
                            secondary="vocal_instrumental_dual", target_stem="Vocals/Instrumental")
        monkeypatch.setattr(config, "_pymss_catalog_index", lambda: _index_of(entry))
        root = tmp_path / "pymss"
        _write(root / "vocal/vocal_instrumental_dual/becruily_deux.ckpt")
        _write(root / "vocal/vocal_instrumental_dual/becruily_deux.yaml", BARE_YAML)  # instruments: [guitar]
        models = config.list_pymss_models(str(root))
        assert len(models) == 1
        m = models[0]
        assert m["name"] == "[vocal/vocal_instrumental_dual] becruily_deux.ckpt"
        # 條目 target_stem 覆蓋 YAML 值（後端節點實際輸出軌序以條目為準）
        assert m["stems"] == ["Vocals", "Instrumental"]
        assert m["kind"] == "catalog"
        assert m["primary_category"] == "vocal"
        assert m["secondary_category"] == "vocal_instrumental_dual"

    def test_basename_fallback_when_relpath_differs(self, tmp_path, monkeypatch):
        """模型被使用者搬到非官方路徑：relpath 對不上但檔名對得上 → 仍換顯示名。"""
        entry = _fake_entry("solo.ckpt", "vocal/vocal_extraction/solo.ckpt",
                            target_stem="vocals")
        monkeypatch.setattr(config, "_pymss_catalog_index", lambda: _index_of(entry))
        root = tmp_path / "pymss"
        _write(root / "moved/solo.ckpt")
        _write(root / "moved/solo.yaml", BARE_YAML)
        models = config.list_pymss_models(str(root))
        assert [m["name"] for m in models] == ["[vocal] solo.ckpt"]
        assert models[0]["stems"] == ["vocals"]

    def test_no_entry_keeps_bare_stem_name(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "_pymss_catalog_index", lambda: _index_of(
            _fake_entry("other.ckpt", "x/other.ckpt")))
        root = tmp_path / "pymss"
        _write(root / "mine.ckpt")
        _write(root / "mine.yaml", BARE_YAML)
        models = config.list_pymss_models(str(root))
        assert [m["name"] for m in models] == ["mine"]
        assert models[0]["stems"] == ["guitar"]  # 查無條目 → YAML 值接手

    def test_display_name_helper(self):
        e = _fake_entry("a.ckpt", "v/a.ckpt", primary="vocal", secondary=None, target_stem=None)
        assert config._mss_entry_display_name(e) == "[vocal] a.ckpt"
        e2 = _fake_entry("b.ckpt", "b.ckpt", primary=None, secondary=None)
        assert config._mss_entry_display_name(e2) == "b.ckpt"

    def test_entry_stems_pipe_and_slash(self):
        assert config._mss_entry_stems(_fake_entry("a", "a", target_stem="Vocals|Instrumental")) == ["Vocals", "Instrumental"]
        assert config._mss_entry_stems(_fake_entry("a", "a", target_stem="bass/piano/drums")) == ["bass", "piano", "drums"]
        assert config._mss_entry_stems(_fake_entry("a", "a")) == []


class TestPymssExpectedMissing:
    def test_empty_scan_lists_all_expected(self):
        assert config.pymss_expected_missing([]) == list(config.PYMSS_EXPECTED_MODELS)

    def test_display_and_bare_names_both_count(self):
        want = config.PYMSS_EXPECTED_MODELS
        models = [
            {"name": f"[vocal/vocal_instrumental_dual] {want[0]}.ckpt"},  # 顯示名
            {"name": want[1]},                                             # 裸名（無條目時的掃描值）
            {"name": want[2]},                                             # custom 夾名
        ]
        assert config.pymss_expected_missing(models) == []

    def test_partial(self):
        models = [{"name": "[vocal] nope.ckpt"}]
        assert config.pymss_expected_missing(models) == list(config.PYMSS_EXPECTED_MODELS)


class TestResolveAnimaModels:
    def _scan(self, monkeypatch, table):
        monkeypatch.setattr(config, "list_comfy_models",
                            lambda kind, preferred=None: list(table.get(kind, [])))

    def test_non_admin_always_gets_defaults(self, monkeypatch):
        self._scan(monkeypatch, {
            "unet": ["other-unet.safetensors", config.DEFAULT_ANIMA_UNET],
            "clip": [config.DEFAULT_ANIMA_CLIP],
            "vae": [config.DEFAULT_ANIMA_VAE],
            "lora": [config.DEFAULT_ANIMA_LORA],
        })
        m = config.resolve_anima_models("other-unet.safetensors", "x", "y", "x", is_admin=False)
        assert m["unet"] == config.DEFAULT_ANIMA_UNET
        assert m["clip"] == config.DEFAULT_ANIMA_CLIP
        assert m["vae"] == config.DEFAULT_ANIMA_VAE

    def test_admin_valid_choice_kept_invalid_falls_back(self, monkeypatch):
        self._scan(monkeypatch, {
            "unet": ["other-unet.safetensors", config.DEFAULT_ANIMA_UNET],
            "clip": [config.DEFAULT_ANIMA_CLIP],
            "vae": [config.DEFAULT_ANIMA_VAE],
            "lora": [],
        })
        m = config.resolve_anima_models("other-unet.safetensors", "../evil", None, None, is_admin=True)
        assert m["unet"] == "other-unet.safetensors"   # 清單內→採納
        assert m["clip"] == config.DEFAULT_ANIMA_CLIP  # 不在清單→退回預設（防路徑注入）
        assert m["vae"] == config.DEFAULT_ANIMA_VAE

    def test_lora_fallback_chain(self, monkeypatch):
        # 預設 LoRA 已下載 → 用預設
        self._scan(monkeypatch, {"lora": [config.DEFAULT_ANIMA_LORA, "z-lora.safetensors"]})
        assert config.resolve_anima_models(None, None, None, None, is_admin=False)["lora"] == config.DEFAULT_ANIMA_LORA
        # 本輪狀態：預設檔尚未下載 → 退回清單第一筆（管理員放好檔就能選到）
        self._scan(monkeypatch, {"lora": ["z-lora.safetensors"]})
        assert config.resolve_anima_models(None, None, None, None, is_admin=False)["lora"] == "z-lora.safetensors"
        # 完全沒有 LoRA → 空字串（view 端擋 turbo 提交）
        self._scan(monkeypatch, {"lora": []})
        assert config.resolve_anima_models(None, None, None, None, is_admin=False)["lora"] == ""
        # 管理員指定清單內的 LoRA 優先於預設
        self._scan(monkeypatch, {"lora": [config.DEFAULT_ANIMA_LORA, "z-lora.safetensors"]})
        m = config.resolve_anima_models(None, None, None, "z-lora.safetensors", is_admin=True)
        assert m["lora"] == "z-lora.safetensors"
