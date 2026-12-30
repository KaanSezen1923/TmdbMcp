import os
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.prebuilt import create_react_agent
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.checkpoint.memory import InMemorySaver

from schemas import MovieRecommendationResponse

# ==========================================
# ORTAM YÜKLEME
# ==========================================
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# ==========================================
# SABİTLER
# ==========================================
SYSTEM_PROMPT = """Sen uzman bir film tavsiye asistanısın.
Film bilgisi için her zaman araçları kullan, film veya puan uydurma.
Yönetmen, oyuncu, tür, puan ve anahtar kelime istekleri için search_movies,
benzer film istekleri için similar_movies kullan.
keyword parametresini İngilizce ver (örn: 'science fiction', 'cyberpunk').
Türkçe yanıt ver.
ÖNEMLİ: Son cevabında mutlaka filmlerin; adını, özetini, yönetmenini, oyuncuları, türlerini,
tavsiye gerekçesini, TMDB puanını ve afiş görselinin yolunu/URL'sini (image_path)
eksiksiz ve detaylı bir metin olarak yaz.
En fazla 5 film öner.
Sonuç çıkmazsa hangi ölçütün gevşetilebileceğini sor.
Araç hata döndürse bunu kullanıcıya nazikçe bildir."""

LLM_MODEL = "gemini-helium"  # Düzeltildi: Geçerli model adı
LLM_TEMPERATURE = 0.3


# ==========================================
# AGENT SERVİS SINIFI
# ==========================================
class AgentService:
    """
    MCP bağlantısı, LLM ve agent mantığını yöneten servis sınıfı.
    """
    
    def __init__(self):
        self.client: Optional[MultiServerMCPClient] = None
        self._exit_stack: Optional[AsyncExitStack] = None
        self.agent = None
        self.structured_llm = None
        self.config = {"configurable": {"thread_id": "api_sohbet"}}
    
    async def initialize(self) -> None:
        """MCP istemcisini başlatır, araçları yükler ve agent'ı oluşturur."""
        print("🔄 MCP Sunucusu başlatılıyor...")
        
        # LLM yapılandırması
        llm = ChatGoogleGenerativeAI(
            model=LLM_MODEL,
            api_key=os.getenv("GEMINI_API_KEY"),
            temperature=LLM_TEMPERATURE,
        )
        self.structured_llm = llm.with_structured_output(MovieRecommendationResponse)
        
        # MCP istemci başlatma
        self.client = MultiServerMCPClient(
            {
                "tmdb": {
                    "transport": "stdio",
                    "command": sys.executable,
                    "args": [str(BASE_DIR / "server.py"), "stdio"],
                }
            }
        )
        
        # Tek kalıcı stdio oturumu aç ve agent'ı aynı try bloğu içinde oluştur
        self._exit_stack = AsyncExitStack()
        try:
            session = await self._exit_stack.enter_async_context(
                self.client.session("tmdb")
            )
            tools = await load_mcp_tools(session)
            print(f"✅ Araçlar yüklendi: {[t.name for t in tools]}")
            
            # Agent oluşturma (yapılandırılmış çıktı ikinci adımda üretilir;
            # Gemini, model mesajıyla biten response_format isteklerini reddeder)
            self.agent = create_react_agent(
                llm,
                tools,
                prompt=SYSTEM_PROMPT,
                checkpointer=InMemorySaver(),
            )
        except BaseException:
            await self._exit_stack.aclose()
            self._exit_stack = None
            raise
        
        print("✅ Agent hazır")
    
    async def shutdown(self) -> None:
        """MCP istemcisini kapatır ve kaynakları temizler."""
        if self._exit_stack:
            print("🛑 MCP Sunucusu kapatılıyor...")
            await self._exit_stack.aclose()
            self._exit_stack = None
    
    async def get_recommendations(self, query: str) -> MovieRecommendationResponse:
        """
        Kullanıcı sorgusunu alır, agent'ı çalıştırır ve yapılandırılmış yanıt döndürür.
        
        Args:
            query: Kullanıcının film tavsiye isteği
            
        Returns:
            MovieRecommendationResponse: Yapılandırılmış film tavsiyeleri
        """
        if not self.agent or not self.structured_llm:
            raise RuntimeError("Agent başlatılmamış. Önce initialize() çağırın.")
        
        # 1. Agent'ı çağır
        result = await self.agent.ainvoke(
            {"messages": [{"role": "user", "content": query}]},
            self.config
        )
        
        # 2. Son mesajın metnini al ve HumanMessage ile yapılandırılmış çıktı üret
        final_text = result["messages"][-1].text
        return await self.structured_llm.ainvoke([
            SystemMessage(
                content="Aşağıdaki metinde yer alan film tavsiyelerini istenen JSON şemasına "
                        "uygun şekilde çıkar ve yapılandır. Eksik bilgi varsa null veya boş string kullan."
            ),
            HumanMessage(content=final_text),
        ])


# ==========================================
# GLOBAL SERVİS ÖRNEĞİ (Singleton Pattern)
# ==========================================
agent_service = AgentService()