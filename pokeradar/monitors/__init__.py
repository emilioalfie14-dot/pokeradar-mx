from .mercadolibre import MercadoLibreMonitor
from .pokemon_news import PokemonNewsMonitor
from .walmart import WalmartMonitor
from .stores import ShopifyMonitor, SitemapJsonLdMonitor, VtexMonitor

# method (config/sources.yaml) -> clase. Agregar una tienda nueva = agregar una línea aquí.
REGISTRY = {
    "pokemon_news": PokemonNewsMonitor,
    "shopify": ShopifyMonitor,
    "vtex": VtexMonitor,
    "sitemap_jsonld": SitemapJsonLdMonitor,
    "mercadolibre_api": MercadoLibreMonitor,
    "walmart_first_party": WalmartMonitor,
    # "manual": sin monitor automático (Amazon: usar Keepa) -> solo enlaces rápidos en el dashboard.
}
