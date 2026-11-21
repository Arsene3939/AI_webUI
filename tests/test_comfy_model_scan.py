"""
模型掃描／把關測試（Spec 2026-11-21 兩頁新增）：
- config.list_pymss_models：pymss 根目錄的 catalog 配對（任意深度 ckpt+同名 yaml）
  與 custom/<資料夾>/ 自訂配對；缺_yaml/缺_ckpt 不入列；結果按 name 排序。
- MSST YAML 的 !!python/tuple 標籤要用寬容 loader 才讀得起來；
  stems＝training.instruments；model_type：use_pope→bs_roformer、num_bands→mel_band_roformer。
- resolve_anima_models：與 resolve_model_names 同款把關——非管理員/髒值退回 DEFAULT_ANIMA_*，
  LoRA 則依「預設存在→預設 / 否則第一筆 / 空清單→空字串」退回。
"""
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
