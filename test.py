# Başka bir dosyada da kullanabilirsiniz
import asyncio
from client import agent_service

async def main():
    await agent_service.initialize()
    try:
        result = await agent_service.get_recommendations("Nolan filmleri")
        print(result.movies)
    finally:
        await agent_service.shutdown()

if __name__ == "__main__":
    asyncio.run(main())
