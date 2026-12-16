from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from app.api.routes import base, data, nlp
from app.core.config import get_settings, Settings
from motor.motor_asyncio import AsyncIOMotorClient
from app.providers.llm.factory import LLMProviderFactory
from app.providers.vector_db.factory import VectorDBProviderFactory
from app.prompts.template_parser import TemplateParser

app = FastAPI()
app_settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=app_settings.FRONTEND_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
# here we will create the connection to the database and the client  
async def startup_db_client():

    settings: Settings = get_settings()
    app.mongo_conn = AsyncIOMotorClient(settings.MONGODB_URL)
    app.db_client = app.mongo_conn[settings.MONGODB_DATABASE]

    llm_provider_factory= LLMProviderFactory(settings)
    vectordb_provider_factory =VectorDBProviderFactory(settings)


    # generation client
    app.generation_client= llm_provider_factory.create(provider=settings.GENERATION_BACKEND)
    app.generation_client.set_generation_model(model_id=settings.GENERATION_MODEL_ID)
    
   # embedding client
    app.embedding_client = llm_provider_factory.create(provider=settings.EMBEDDING_BACKEND)
    app.embedding_client.set_embedding_model(model_id=settings.EMBEDDING_MODEL_ID,
                                             embedding_size=settings.EMBEDDING_MODEL_SIZE)

    #vector db client
    app.vectordb_client= vectordb_provider_factory.create(provider=settings.VECTOR_DB_BACKEND)
    app.vectordb_client.connect()

    # template parser
    app.template_parser = TemplateParser(
                language=settings.PRIMARY_LANG,
                default_language=settings.DEFAULT_LANG)

# when app shutdown =>close connection
async def shutdown_db_client():
    app.mongo_conn.close()
    app.vectordb_client.disconnect()


#app.router.lifespan.on_startup.append(startup_db_client)
#app.router.lifespan.on_shutdown.append(shutdown_db_client)

app.on_event("startup")(startup_db_client)
app.on_event("shutdown")(shutdown_db_client)

app.include_router(base.base_router, prefix="/api")
app.include_router(data.data_router, prefix="/api")
app.include_router(nlp.nlp_router, prefix="/api")

# Vite writes the production React build here. API routes are registered first,
# so this catch-all static mount only handles the UI and its assets.
static_dir = Path(__file__).resolve().parent / "static"
app.mount(
    "/",
    StaticFiles(directory=str(static_dir), html=True, check_dir=False),
    name="frontend",
)
