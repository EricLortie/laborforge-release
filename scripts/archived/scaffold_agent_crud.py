#!/usr/bin/env python3
"""
scripts/scaffold_agent_crud.py

Scaffold Agent‐CRUD for LaborForge:

1. modules/database.py       → SQLAlchemy engine, session, Base
2. modules/models.py   → Agent ORM model
3. modules/api/agents.py → FastAPI router with full CRUD
4. runtime/api.py      → FastAPI app + auto-create tables + /health
5. .env.example        → stub DATABASE_URL
"""
import os
from pathlib import Path
import textwrap

FILES = {
    "modules/database.py": textwrap.dedent("""
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker, declarative_base
        import os

        # You can override DATABASE_URL in your .env or env vars
        DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///data/app.db")

        # For sqlite only: disable same-thread check
        connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

        engine = create_engine(DATABASE_URL, connect_args=connect_args)
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        Base = declarative_base()
    """),

    "modules/models.py": textwrap.dedent("""
        from sqlalchemy import Column, String, Float, Boolean, JSON, TIMESTAMP, func
        from modules.database       import init_db, engine, Base                                         
        class Agent(Base):
            __tablename__ = "agents"

            id = Column(String, primary_key=True, index=True)
            name = Column(String, nullable=False)
            persona = Column(String, nullable=True)
            capabilities = Column(JSON, default=[])
            provider = Column(String, nullable=True)
            tools = Column(JSON, default={})
            confidence = Column(Float, default=0.85)
            memory_scope = Column(String, default="all")
            enabled = Column(Boolean, default=True)
            created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
            updated_at = Column(
                TIMESTAMP(timezone=True),
                server_default=func.now(),
                onupdate=func.now()
            )
    """),

    "modules/api/agents.py": textwrap.dedent("""
        from fastapi import APIRouter, Depends, HTTPException
        from pydantic import BaseModel, Field
        from sqlalchemy.orm import Session
        from modules.database       import SessionLocal init_db, engine, Base        from modules.models import Agent as AgentModel

        # ensure tables exist
        Base.metadata.create_all(bind=engine)

        router = APIRouter(prefix="/agents", tags=["agents"])

        class AgentSchema(BaseModel):
            id: str
            name: str
            persona: str | None = None
            capabilities: list[str] = Field(default_factory=list)
            provider: str | None = None
            tools: dict = Field(default_factory=dict)
            confidence: float = 0.85
            memory_scope: str = "all"
            enabled: bool = True

            class Config:
                from_attributes = True  # Pydantic V2: renamed from orm_mode

        def get_db():
            db = SessionLocal()
            try:
                yield db
            finally:
                db.close()

        @router.get("/", response_model=list[AgentSchema])
        def list_agents(db: Session = Depends(get_db)):
            return db.query(AgentModel).all()

        @router.post("/", response_model=AgentSchema)
        def create_agent(agent: AgentSchema, db: Session = Depends(get_db)):
            if db.query(AgentModel).get(agent.id):
                raise HTTPException(400, "Agent already exists")
            ent = AgentModel(**agent.dict())
            db.add(ent); db.commit(); db.refresh(ent)
            return ent

        @router.get("/{agent_id}", response_model=AgentSchema)
        def get_agent(agent_id: str, db: Session = Depends(get_db)):
            ent = db.query(AgentModel).get(agent_id)
            if not ent:
                raise HTTPException(404, "Not found")
            return ent

        @router.put("/{agent_id}", response_model=AgentSchema)
        def update_agent(agent_id: str, payload: AgentSchema, db: Session = Depends(get_db)):
            ent = db.query(AgentModel).get(agent_id)
            if not ent:
                raise HTTPException(404, "Not found")
            for k, v in payload.dict().items():
                setattr(ent, k, v)
            db.commit(); db.refresh(ent)
            return ent

        @router.delete("/{agent_id}", status_code=204)
        def delete_agent(agent_id: str, db: Session = Depends(get_db)):
            ent = db.query(AgentModel).get(agent_id)
            if not ent:
                raise HTTPException(404, "Not found")
            db.delete(ent); db.commit()
    """),

    "runtime/api.py": textwrap.dedent("""
        #!/usr/bin/env python3
        from fastapi import FastAPI
        from modules.database       import init_db, engine, Base
        from modules.models import Agent
        from modules.api.agents import router as agents_router

        # auto-create all tables on startup
        Base.metadata.create_all(bind=engine)

        app = FastAPI(
            title="LaborForge API",
            description="CRUD for agent definitions and future services"
        )
        app.include_router(agents_router)

        @app.get("/health", tags=["health"])
        def health():
            return {"status": "ok"}
    """),

    ".env.example": textwrap.dedent("""
        # Copy to .env or set in your environment
        DATABASE_URL=sqlite:///data/app.db
    """)
}

def main():
    root = Path(__file__).parent.parent
    for rel_path, content in FILES.items():
        dest = root / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            print(f"⚠️  {rel_path} already exists — skipping")
            continue
        dest.write_text(content.lstrip(), encoding="utf-8")
        print(f"✅ Created {rel_path}")

    print(textwrap.dedent("""
        \n🎉 Scaffold complete!

        Next steps:
        1) Install new dependencies:
           • fastapi
           • uvicorn
           • sqlalchemy
           • pydantic
           (e.g. `poetry add fastapi uvicorn sqlalchemy pydantic` 
            or `pip install fastapi uvicorn sqlalchemy pydantic`)

        2) Update docker-compose.yml:
           Add a 'web' service to serve the API on port 8000. For example:

             web:
               build:
                 context: .
                 dockerfile: docker/Dockerfile
               container_name: laborforge_api
               working_dir: /app
               volumes:
                 - .:/app
               ports:
                 - "8000:8000"
               env_file:
                 - .env
               command: >
                 uvicorn runtime.api:app
                   --host 0.0.0.0
                   --port 8000
                   --reload
               depends_on:
                 - laborforge

        3) Rebuild & launch:
           $ docker-compose up --build

        4) Or run locally:
           $ uvicorn runtime.api:app --reload --port 8000

        5) Browse:
           • Open http://localhost:8000/docs for OpenAPI UI
           • Hit http://localhost:8000/agents to list (empty) agents
    """))

if __name__ == "__main__":
    main()
