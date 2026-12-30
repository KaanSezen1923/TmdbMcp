import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv
from fastmcp import FastMCP

load_dotenv(Path(__file__).with_name(".env"))

mcp = FastMCP(name="Tmdb-Movie")

# ==============================================================================
# YENİ: Tür listesi için önbellek (Cache) değişkenleri
# ==============================================================================
_GENRE_MAPPING_CACHE: dict[str, int] | None = None
_GENRE_NAMES_CACHE: list[str] | None = None


def get_json(url: str, params: dict, headers: dict | None = None) -> dict:
    """Ortak GET isteği. Hata mesajına API anahtarını sızdırmaz."""
    try:
        response = requests.get(url, params=params, headers=headers, timeout=10)
    except requests.RequestException as exc:
        raise RuntimeError(f"Bağlantı hatası: {type(exc).__name__}") from None
    if not response.ok:
        raise RuntimeError(f"API hatası: HTTP {response.status_code}")
    return response.json()


def tmdb_get(path: str, **params) -> dict:
    api_key = os.getenv("TMDB_API_KEY")
    if not api_key:
        raise RuntimeError("TMDB_API_KEY tanımlı değil.")
    params.setdefault("language", "tr-TR")
    headers = {"accept": "application/json", "Authorization": f"Bearer {api_key}"}
    return get_json(f"https://api.themoviedb.org/3/{path}", params, headers)


def normalize(name: str) -> str:
    name = name.replace("İ", "i").lower().replace("ı", "i")
    return " ".join(name.replace("-", " ").split())


def _enrich_movie(m: dict, cast_limit: int) -> dict:
    details = tmdb_get(f"movie/{m['id']}", append_to_response="credits")
    credits = details.get("credits", {})
    poster = m.get("poster_path") or details.get("poster_path")
    return {
        "id": m["id"],
        "title": m.get("title"),
        "release_date": m.get("release_date"),
        "tmdb_rating": m.get("vote_average"),
        "overview": m.get("overview"),
        "poster_path": f"https://image.tmdb.org/t/p/w500{poster}" if poster else None,
        "genres": [g["name"] for g in details.get("genres", [])],
        "directors": [
            c["name"] for c in credits.get("crew", []) if c.get("job") == "Director"
        ],
        "cast": [c["name"] for c in credits.get("cast", [])[:cast_limit]],
    }


def simplify(movies: list[dict], limit: int = 10, cast_limit: int = 5) -> list[dict]:
    selected = movies[:limit]
    if not selected:
        return []
    with ThreadPoolExecutor(max_workers=min(10, len(selected))) as executor:
        return list(executor.map(lambda m: _enrich_movie(m, cast_limit), selected))


def find_id(kind: str, query: str) -> int:
    """kind: person, keyword veya movie. İlk arama sonucunun id'sini döndürür."""
    results = tmdb_get(f"search/{kind}", query=query).get("results", [])
    if not results:
        raise ValueError(f"Sonuç bulunamadı: {query}")
    return results[0]["id"]


# ==============================================================================
# GÜNCELLENDİ: Tür listesi artık her seferinde API'den çekilmiyor, önbellekten okunuyor.
# ==============================================================================
def genre_ids(names: list[str]) -> list[int]:
    global _GENRE_MAPPING_CACHE, _GENRE_NAMES_CACHE
    
    # İlk çağrıda API'den çek ve önbelleğe al
    if _GENRE_MAPPING_CACHE is None:
        genres = tmdb_get("genre/movie/list")["genres"]
        _GENRE_MAPPING_CACHE = {normalize(g["name"]): g["id"] for g in genres}
        _GENRE_NAMES_CACHE = [g["name"] for g in genres]

    unknown = [n for n in names if normalize(n) not in _GENRE_MAPPING_CACHE]
    if unknown:
        valid = ", ".join(_GENRE_NAMES_CACHE)
        raise ValueError(f"Bilinmeyen tür: {unknown}. Geçerli türler: {valid}")
    
    return [_GENRE_MAPPING_CACHE[normalize(n)] for n in names]


def discover(**params) -> list[dict]:
    params.setdefault("sort_by", "popularity.desc")
    return tmdb_get("discover/movie", **params).get("results", [])


# ==============================================================================
# YENİ: N+1 sorununu çözmek için tek bir filmin keyword'ünü kontrol eden yardımcı fonksiyon
# ==============================================================================
def _check_movie_keyword(movie_id: int, target_keyword_id: int) -> bool:
    """Belirtilen filmin, hedef anahtar kelimeye sahip olup olmadığını kontrol eder."""
    try:
        keywords = tmdb_get(f"movie/{movie_id}/keywords").get("keywords", [])
        return any(k["id"] == target_keyword_id for k in keywords)
    except Exception:
        # Hata durumunda güvenli tarafı seçip 'eşleşmiyor' döndürüyoruz
        return False


@mcp.tool()
def search_movies(
    director: str | None = None,
    actor: str | None = None,
    genres: list[str] | None = None,
    min_rating: float | None = None,
    keyword: str | None = None,
    min_votes: int = 500,
) -> list[dict]:
    """Filmleri yönetmen, oyuncu, tür, TMDB puanı ve İngilizce anahtar kelimeye
    göre arar. Verilen ölçütlerin tümü birlikte uygulanır; birden fazla türde
    en az biri yeterlidir."""
    if not any([director, actor, genres, keyword, min_rating is not None]):
        raise ValueError("En az bir ölçüt verilmelidir.")

    actor_id = find_id("person", actor) if actor else None
    keyword_id = find_id("keyword", keyword) if keyword else None
    wanted = set(genre_ids(genres)) if genres else set()

    if not director:
        params = {}
        if actor_id:
            params["with_cast"] = actor_id
        if wanted:
            params["with_genres"] = "|".join(map(str, wanted))
        if keyword_id:
            params["with_keywords"] = keyword_id
        if min_rating is not None:
            params["vote_average.gte"] = min_rating
            params["vote_count.gte"] = min_votes
            params["sort_by"] = "vote_average.desc"
        return simplify(discover(**params))

    # discover'da yalnızca yönetmene göre filtre yok, filmografiden süzüyoruz
    director_id = find_id("person", director)
    crew = tmdb_get(f"person/{director_id}/movie_credits").get("crew", [])
    movies = [m for m in crew if m.get("job") == "Director"]

    if actor_id:
        cast = tmdb_get(f"person/{actor_id}/movie_credits").get("cast", [])
        acted = {m["id"] for m in cast}
        movies = [m for m in movies if m["id"] in acted]
        
    if wanted:
        movies = [m for m in movies if wanted & set(m.get("genre_ids", []))]
        
    if min_rating is not None:
        movies = [
            m for m in movies
            if m.get("vote_average", 0) >= min_rating
            and m.get("vote_count", 0) >= min_votes
        ]
        
    # ==========================================================================
    # GÜNCELLENDİ: N+1 sorunu ThreadPoolExecutor ile paralel işleme çözülerek giderildi.
    # ==========================================================================
    if keyword_id and movies:
        with ThreadPoolExecutor(max_workers=min(10, len(movies))) as executor:
            # executor.map, girdi sırasını koruyarak sonuçları döndürür
            has_keyword_flags = list(executor.map(
                lambda m: _check_movie_keyword(m["id"], keyword_id), 
                movies
            ))
        
        # Sadece keyword'ü eşleşen filmleri filtrele
        movies = [m for m, has_kw in zip(movies, has_keyword_flags) if has_kw]

    movies.sort(key=lambda m: m.get("popularity", 0), reverse=True)
    return simplify(movies)


@mcp.tool()
def similar_movies(title: str) -> dict:
    """Adı verilen filme benzer filmleri önerir."""
    results = tmdb_get("search/movie", query=title).get("results", [])
    if not results:
        raise ValueError(f"Film bulunamadı: {title}")
    source = results[0]
    recs = tmdb_get(f"movie/{source['id']}/recommendations").get("results", [])
    return {"source": simplify([source])[0], "similar": simplify(recs)}


if __name__ == "__main__":
    transport = sys.argv[1] if len(sys.argv) > 1 else "stdio"
    print(f"Sunucu başlıyor: {transport}", file=sys.stderr)

    if transport == "stdio":
        mcp.run(transport="stdio")
    elif transport == "sse":
        mcp.run(transport="sse", host="127.0.0.1", port=8050)
    elif transport == "streamable-http":
        mcp.run(transport="streamable-http", host="127.0.0.1", port=8050,
                stateless_http=True)
    else:
        raise ValueError(f"Bilinmeyen transport: {transport}")