"""Las estaciones de la plataforma, de oeste a este.

Las coordenadas apuntan al centro de las pistas, comprobado sobre el mapa de OpenSnowMap.
`access` es a donde se llega en coche: la carretera de acceso o el aparcamiento. En Grandvalira, Soldeu.
Las cotas son aproximadas: revisadlas con la web de cada estacion.
"""

def _r(id, name, short, region, lat, lon, base, top, access):
    return {"_id": id, "name": name, "short": short, "region": region,
            "lat": lat, "lon": lon, "base_m": base, "top_m": top, "access": access}


RESORTS = [
    _r("astun-candanchu", "Astún-Candanchú", "Candanchú", "aragon", 42.79, -0.52, 1500, 2400, (42.7904, -0.5229)),
    _r("formigal-panticosa", "Formigal-Panticosa", "Formigal", "aragon", 42.77, -0.406, 1500, 2250, (42.7735, -0.3665)),
    _r("cerler", "Cerler", "Cerler", "aragon", 42.565, 0.55, 1500, 2630, (42.588, 0.538)),
    _r("boi-taull", "Boí Taüll", "Boí Taüll", "catalunya", 42.476, 0.87, 2020, 2751, (42.4778, 0.8706)),
    _r("baqueira-beret", "Baqueira Beret", "Baqueira", "catalunya", 42.70, 0.971, 1500, 2610, (42.7, 0.932)),
    _r("espot", "Espot Esquí", "Espot", "catalunya", 42.55, 1.081, 1500, 2500, (42.572, 1.092)),
    _r("port-aine", "Port Ainé", "Port Ainé", "catalunya", 42.423, 1.21, 1650, 2440, (42.4305, 1.2125)),
    _r("pal-arinsal", "Pal Arinsal", "Pal Arinsal", "andorra", 42.55, 1.47, 1550, 2560, (42.5463, 1.4693)),
    _r("ordino-arcalis", "Ordino Arcalís", "Arcalís", "andorra", 42.63, 1.49, 1940, 2625, (42.632, 1.4885)),
    _r("grandvalira", "Grandvalira", "Grandvalira", "andorra", 42.548, 1.678, 1710, 2640, (42.5767, 1.6672)),
    _r("masella", "Masella", "Masella", "catalunya", 42.338, 1.90, 1600, 2535, (42.349, 1.9)),
    _r("la-molina", "La Molina", "La Molina", "catalunya", 42.322, 1.947, 1700, 2445, (42.3365, 1.9435)),
]
RESORT_IDS = {r["_id"] for r in RESORTS}
REGIONS = {"aragon": "Aragón", "catalunya": "Catalunya", "andorra": "Andorra"}

# Ciudades de salida para calcular el coste del viaje.
CITIES = {
    "barcelona": ("Barcelona", 41.39, 2.17), "girona": ("Girona", 41.98, 2.82),
    "huesca": ("Huesca", 42.14, -0.41), "lleida": ("Lleida", 41.62, 0.62),
    "tarragona": ("Tarragona", 41.12, 1.25), "zaragoza": ("Zaragoza", 41.65, -0.89),
}
