from __future__ import annotations

from ..config import SiteConfig
from .arz import ArzAdapter
from .autoopt import AutooptAdapter
from .autorota import AutorotaAdapter
from .base import BaseAdapter
from .exist import ExistAdapter
from .gruzrazbor import GruzrazborAdapter
from .generic import GenericAdapter
from .hardkam import HardkamAdapter
from .kamarik import KamarikAdapter
from .nochnoj import NochnojAdapter
from .opex import OpexAdapter
from .remzap import RemzapAdapter
from .topdiesel import TopdieselAdapter
from .yarkamp import YarkampAdapter

GENERIC_SITE_KEYS: tuple[str, ...] = (
    "gazkamaz",
    "kamazparts",
    "iziavto",
    "migauto",
    "azkamaz",
    "maxdetal",
    "belak",
    "autolong",
    "daliavto",
    "tmk",
    "bigcar",
    "smtrucker",
    "gruzshop",
    "etsp",
    "truckdrive",
    "truckdetal",
    "soyuzdetaley",
    "sotrans",
    "eurotp",
    "manscania",
    "truckplast",
    "shopae",
    "koriphey",
    "kamazey",
    "detalkam",
    "chelnyzap",
    "kamavto",
    "mazrezerv",
    "mazcentr",
    "gazdetal",
    "avtoall",
    "pasker",
    "konsulavto",
    "baltkam",
    "truckmotors",
    "uralzap",
    "yamzmarket",
    "dizelpart",
    "spectehzap",
    "uralkamaz",
    "tonarauto",
    "lorritrans",
    "autoprofi",
    "partsvag",
)

ADAPTERS: dict[str, type[BaseAdapter]] = {
    "remzap": RemzapAdapter,
    "nochnoj": NochnojAdapter,
    "kamarik": KamarikAdapter,
    "arz": ArzAdapter,
    "opex": OpexAdapter,
    "autorota": AutorotaAdapter,
    "autoopt": AutooptAdapter,
    "topdiesel": TopdieselAdapter,
    "yarkamp": YarkampAdapter,
    "hardkam": HardkamAdapter,
    "exist": ExistAdapter,
    "gruzrazbor": GruzrazborAdapter,
    **{key: GenericAdapter for key in GENERIC_SITE_KEYS},
}


def build_adapters(configs: list[SiteConfig]) -> list[BaseAdapter]:
    adapters: list[BaseAdapter] = []
    for config in configs:
        if config.adapter == "generic":
            adapter_cls: type[BaseAdapter] | None = GenericAdapter
        else:
            adapter_cls = ADAPTERS.get(config.adapter)
        if adapter_cls is None:
            raise RuntimeError(f"Неизвестный адаптер: {config.adapter}")
        adapters.append(adapter_cls(config))
    return adapters
