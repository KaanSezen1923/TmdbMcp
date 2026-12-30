from typing import List
from pydantic import BaseModel, Field


# ==========================================
# GİRDİ ŞEMASI
# ==========================================
class ChatRequest(BaseModel):
    """API'ye gelen istek yapısı"""
    query: str = Field(
        description="Kullanıcının film tavsiye isteği",
        min_length=3,
        examples=["Christopher Nolan'ın yüksek puanlı bilim kurgu filmleri"]
    )


# ==========================================
# ÇIKTI ŞEMALARI
# ==========================================
class Movie(BaseModel):
    """Tek bir film bilgisi"""
    title: str = Field(description="Film adı")
    overview: str = Field(description="Film özeti")
    director: str = Field(description="Yönetmen")
    cast: List[str] = Field(description="Başlıca oyuncular listesi")
    genre: List[str] = Field(description="Film türleri listesi")
    reason: str = Field(description="Neden tavsiye edildiğine dair kısa açıklama")
    tmdb_puanı: float = Field(description="TMDB puanı (örn: 8.5)")
    image_path: str = Field(description="Film afişi URL'si veya dosya yolu")


class MovieRecommendationResponse(BaseModel):
    """API'den dönen yapılandırılmış yanıt"""
    movies: List[Movie] = Field(description="Tavsiye edilen filmler listesi")
    message: str = Field(description="Kullanıcıya verilen genel yanıt veya ek not")