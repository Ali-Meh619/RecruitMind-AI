import asyncio
from sqlalchemy.orm import Session
from app.db import SessionLocal
from app.copilot import RecruiterCopilot
from app.services import build_services

async def main():
    db = SessionLocal()
    services = build_services()
    copilot = RecruiterCopilot(services, db)
    
    async for chunk in copilot.stream_response(
        message="give me details of Ali, where worked or studied",
        history=[]
    ):
        print(chunk)

if __name__ == "__main__":
    asyncio.run(main())