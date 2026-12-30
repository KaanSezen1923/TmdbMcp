from contextlib import asynccontextmanager
from fastapi import FastAPI,HTTPException
from schemas import ChatRequest,MovieRecommendationResponse
import uvicorn
from client import agent_service

@asynccontextmanager
async def lifespan(app:FastAPI):
    "Sunucu başlatırken agent başlatılır kapanırken temizler."
    await agent_service.initialize()
    yield
    await agent_service.shutdown()

app=FastAPI(
    title="TMDB MCP Sertver",
    lifespan=lifespan
)

@app.post("/recommend",response_model=MovieRecommendationResponse)
async def get_movie_recommendations(request:ChatRequest):
    try:
        result=await agent_service.get_recommendations(request.query)
        return result
    except ValueError as ve:
        raise HTTPException(
            status_code=400,
            detail=f"Geçersiz istek veya veri hatası: {str(ve)}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Sunucu iç hatası: {str(e)}"
        )

@app.get("/health")
def health():
    return {
        "status": "healthy",
        "service":"Movie Recommendation Api"
    }

if __name__ == "__main__":
    uvicorn.run(app=app,port=3000)