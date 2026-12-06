"""Магазины физических носителей и карта мира из реальных границ стран.

Геометрия стран берётся из Natural Earth (data/countries.geojson, 110m) —
это настоящие контуры и границы. Карта строится в равнопромежуточной
проекции, а viewBox подбирается под выбранный уровень:
- нет выбора        -> весь мир (все материки и страны);
- выбрана страна    -> карта приближается к границам этой страны;
- выбран город      -> карта приближается к району города.
Маркеры магазинов ставятся в реальные координаты (широта/долгота).
"""

import json
import math
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
GEOJSON = DATA / "countries.geojson"

# Соответствие «страна магазина» -> имя страны в Natural Earth (ADMIN)
COUNTRY_GEO = {
    "Россия": "Russia",
    "Великобритания": "United Kingdom",
    "Германия": "Germany",
    "Франция": "France",
    "Нидерланды": "Netherlands",
    "США": "United States of America",
    "Канада": "Canada",
    "Япония": "Japan",
    "Австралия": "Australia",
    "Испания": "Spain",
    "Италия": "Italy",
}

# Магазины: реальные координаты (lat, lon)
STORES = [
    # Великобритания
    {"country": "Великобритания", "city": "Лондон", "name": "Rough Trade East", "addr": "Old Truman Brewery, Brick Ln", "formats": "CD, винил", "lat": 51.5216, "lon": -0.0765},
    {"country": "Великобритания", "city": "Лондон", "name": "Sister Ray", "addr": "75 Berwick St, Soho", "formats": "CD, винил", "lat": 51.5136, "lon": -0.1321},
    {"country": "Великобритания", "city": "Лондон", "name": "Sounds of the Universe", "addr": "7 Broadwick St, Soho", "formats": "винил", "lat": 51.5137, "lon": -0.1322},
    {"country": "Великобритания", "city": "Лондон", "name": "Honest Jon's", "addr": "278 Portobello Rd", "formats": "винил", "lat": 51.5215, "lon": -0.2050},
    {"country": "Великобритания", "city": "Манчестер", "name": "Piccadilly Records", "addr": "53 Oldham St", "formats": "CD, винил", "lat": 53.4830, "lon": -2.2350},
    # Германия
    {"country": "Германия", "city": "Берлин", "name": "Dussmann", "addr": "Friedrichstraße 90", "formats": "CD, винил", "lat": 52.5229, "lon": 13.3878},
    {"country": "Германия", "city": "Берлин", "name": "Space Hall", "addr": "Zossener Str. 33", "formats": "CD, винил", "lat": 52.4890, "lon": 13.3940},
    {"country": "Германия", "city": "Берлин", "name": "Oye Records", "addr": "Oderberger Str. 4", "formats": "винил", "lat": 52.5400, "lon": 13.4100},
    {"country": "Германия", "city": "Мюнхен", "name": "Ludwig Beck", "addr": "Marienplatz 11", "formats": "CD", "lat": 48.1370, "lon": 11.5750},
    # Франция
    {"country": "Франция", "city": "Париж", "name": "Fnac Forum des Halles", "addr": "1-7 Rue Pierre Lescot", "formats": "CD, винил", "lat": 48.8620, "lon": 2.3470},
    {"country": "Франция", "city": "Париж", "name": "Gibert Joseph", "addr": "26-34 Bd Saint-Michel", "formats": "CD, винил", "lat": 48.8510, "lon": 2.3440},
    {"country": "Франция", "city": "Париж", "name": "Crocojazz", "addr": "Rue de la Ferronnerie", "formats": "винил", "lat": 48.8600, "lon": 2.3480},
    # Нидерланды
    {"country": "Нидерланды", "city": "Амстердам", "name": "Concerto", "addr": "Utrechtsestraat 52", "formats": "CD, винил", "lat": 52.3667, "lon": 4.8917},
    {"country": "Нидерланды", "city": "Амстердам", "name": "Record Palace", "addr": "Weteringschans 85", "formats": "винил", "lat": 52.3620, "lon": 4.8890},
    # Испания
    {"country": "Испания", "city": "Мадрид", "name": "El Corte Inglés", "addr": "Calle de Preciados", "formats": "CD", "lat": 40.4200, "lon": -3.7050},
    {"country": "Испания", "city": "Барселона", "name": "Discos Paradiso", "addr": "Carrer de la Lluna", "formats": "винил", "lat": 41.3820, "lon": 2.1660},
    # Италия
    {"country": "Италия", "city": "Милан", "name": "Ricordi", "addr": "Via Berchet", "formats": "CD", "lat": 45.4640, "lon": 9.1900},
    # США
    {"country": "США", "city": "Нью-Йорк", "name": "Rough Trade NYC", "addr": "30 Rockefeller Plaza", "formats": "CD, винил", "lat": 40.7191, "lon": -73.9611},
    {"country": "США", "city": "Нью-Йорк", "name": "Generation Records", "addr": "210 Thompson St", "formats": "CD, винил", "lat": 40.7260, "lon": -74.0000},
    {"country": "США", "city": "Нью-Йорк", "name": "Other Music", "addr": "15 E 4th St", "formats": "CD, винил", "lat": 40.7270, "lon": -73.9930},
    {"country": "США", "city": "Лос-Анджелес", "name": "Amoeba Music", "addr": "6400 Sunset Blvd", "formats": "CD, винил", "lat": 34.0967, "lon": -118.3290},
    {"country": "США", "city": "Лос-Анджелес", "name": "Permanent Records", "addr": "5110 York Blvd", "formats": "винил", "lat": 34.1170, "lon": -118.2080},
    {"country": "США", "city": "Чикаго", "name": "Reckless Records", "addr": "3126 N Broadway", "formats": "CD, винил", "lat": 41.9100, "lon": -87.6760},
    {"country": "США", "city": "Сан-Франциско", "name": "Amoeba SF", "addr": "1855 Haight St", "formats": "CD, винил", "lat": 37.7690, "lon": -122.4520},
    # Канада
    {"country": "Канада", "city": "Торонто", "name": "Rotate This", "addr": "801 Queen St W", "formats": "CD, винил", "lat": 43.6460, "lon": -79.4210},
    {"country": "Канада", "city": "Монреаль", "name": "Aux 33 Tours", "addr": "1375 Mont-Royal Ave E", "formats": "винил", "lat": 45.5230, "lon": -73.5750},
    # Япония
    {"country": "Япония", "city": "Токио", "name": "Disk Union Shinjuku", "addr": "3-34-1 Shinjuku", "formats": "CD, винил", "lat": 35.6938, "lon": 139.7034},
    {"country": "Япония", "city": "Токио", "name": "Tower Records Shibuya", "addr": "1-22-14 Jinnan", "formats": "CD, винил", "lat": 35.6595, "lon": 139.7005},
    {"country": "Япония", "city": "Токио", "name": "Disk Union Ochanomizu", "addr": "Kanda-Surugadai", "formats": "винил", "lat": 35.6980, "lon": 139.7650},
    # Австралия
    {"country": "Австралия", "city": "Мельбурн", "name": "JB Hi-Fi Bourke St", "addr": "225 Bourke St", "formats": "CD, винил", "lat": -37.8136, "lon": 144.9631},
    {"country": "Австралия", "city": "Сидней", "name": "Red Eye Records", "addr": "66 King St", "formats": "CD, винил", "lat": -33.8690, "lon": 151.2060},
    # Россия
    {"country": "Россия", "city": "Москва", "name": "Дом Культуры", "addr": "ул. Тверская", "formats": "CD, винил", "lat": 55.7558, "lon": 37.6173},
    {"country": "Россия", "city": "Москва", "name": "Винтаж", "addr": "Покровка", "formats": "винил", "lat": 55.7580, "lon": 37.6480},
    {"country": "Россия", "city": "Санкт-Петербург", "name": "Винил-мастерская", "addr": "Невский проспект", "formats": "CD, винил", "lat": 59.9343, "lon": 30.3351},
    {"country": "Россия", "city": "Санкт-Петербург", "name": "Ленвинил", "addr": "Лиговский проспект", "formats": "винил", "lat": 59.9280, "lon": 30.3550},
]


# ---------- геометрия ----------

_geo_cache = None


def _load_geo():
    global _geo_cache
    if _geo_cache is not None:
        return _geo_cache
    try:
        _geo_cache = json.loads(GEOJSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _geo_cache = {"features": []}
    return _geo_cache


def _rings(geometry):
    """Все внешние/внутренние кольца геометрии (Polygon/MultiPolygon)."""
    if not geometry:
        return []
    t = geometry.get("type")
    coords = geometry.get("coordinates") or []
    if t == "Polygon":
        return coords
    if t == "MultiPolygon":
        return [ring for poly in coords for ring in poly]
    return []


def _iter_country_rings(name_geo):
    for f in _load_geo().get("features", []):
        admin = f.get("properties", {}).get("ADMIN") or f.get("properties", {}).get("NAME")
        if admin == name_geo:
            yield from _rings(f.get("geometry"))


def _country_bbox(name_geo):
    lons, lats = [], []
    for ring in _iter_country_rings(name_geo):
        for lon, lat in ring:
            lons.append(lon)
            lats.append(lat)
    if not lons:
        return None
    return (min(lons), min(lats), max(lons), max(lats))


def _bbox_of_points(points):
    lons = [p["lon"] for p in points]
    lats = [p["lat"] for p in points]
    return (min(lons), min(lats), max(lons), max(lats))


# ---------- публичное API ----------

def countries():
    seen = []
    for s in STORES:
        if s["country"] not in seen:
            seen.append(s["country"])
    return seen


def cities(country):
    seen = []
    for s in STORES:
        if s["country"] == country and s["city"] not in seen:
            seen.append(s["city"])
    return seen


def search(country=None, city=None):
    out = STORES
    if country:
        out = [s for s in out if s["country"] == country]
    if city:
        out = [s for s in out if s["city"] == city]
    return out


def _project(lon, lat, bbox):
    """(lon, lat) -> координаты viewBox (0..1000 x 0..500), с учётом bbox."""
    minx, miny, maxx, maxy = bbox
    # сохраняем пропорции: расширяем bbox до 2:1
    w = max(maxx - minx, 1e-6)
    h = max(maxy - miny, 1e-6)
    if w / h > 2:
        need_h = w / 2
        cy = (miny + maxy) / 2
        miny, maxy = cy - need_h / 2, cy + need_h / 2
    else:
        need_w = h * 2
        cx = (minx + maxx) / 2
        minx, maxx = cx - need_w / 2, cx + need_w / 2
    x = (lon - minx) / (maxx - minx) * 1000
    y = (maxy - lat) / (maxy - miny) * 500
    return x, y


def map_svg(country=None, city=None):
    """Строит SVG карты: страны (контуры) и маркеры магазинов.

    Уровень зума:
    - country не задан         -> весь мир;
    - задана страна            -> bbox страны;
    - задана страна и город    -> bbox города (по магазинам города).
    Возвращает dict: {paths: [(d, is_selected)], markers, view, level}.
    """
    stores = search(country or None, city or None)

    # bbox по уровню
    if country and city:
        pts = search(country, city)
        bbox = _bbox_of_points(pts) if pts else _country_bbox(COUNTRY_GEO.get(country, ""))
        level = "city"
    elif country:
        bbox = _country_bbox(COUNTRY_GEO.get(country, ""))
        if not bbox:
            pts = search(country)
            bbox = _bbox_of_points(pts) if pts else (-180, -90, 180, 90)
        level = "country"
    else:
        bbox = (-180, -90, 180, 90)
        level = "world"

    # небольшой отступ вокруг страны/города
    if level != "world" and bbox:
        minx, miny, maxx, maxy = bbox
        padx = (maxx - minx) * 0.08 or 1
        pady = (maxy - miny) * 0.08 or 1
        bbox = (minx - padx, miny - pady, maxx + padx, maxy + pady)

    selected = COUNTRY_GEO.get(country) if country else None

    # контуры стран: на уровне города контуры страны занимают весь кадр
    # (это бессмысленно), поэтому город показываем на нейтральном фоне с сеткой;
    # на уровне страны и мира рисуем все страны, выбранную — подсвечиваем
    paths = []
    if level != "city":
        for f in _load_geo().get("features", []):
            admin = f.get("properties", {}).get("ADMIN")
            is_sel = admin == selected
            for ring in _rings(f.get("geometry")):
                pts = [_project(lon, lat, bbox) for lon, lat in ring]
                if len(pts) < 3:
                    continue
                d = "M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in pts) + " Z"
                paths.append({"d": d, "selected": is_sel})

    markers = []
    for s in stores:
        x, y = _project(s["lon"], s["lat"], bbox)
        markers.append(
            {
                "x": round(x, 1),
                "y": round(y, 1),
                "name": s["name"],
                "city": s["city"],
                "country": s["country"],
                "addr": s["addr"],
                "formats": s["formats"],
            }
        )

    return {
        "paths": paths,
        "markers": markers,
        "level": level,
        "country": country,
        "city": city,
    }
