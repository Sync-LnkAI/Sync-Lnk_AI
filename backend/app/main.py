from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from backend.app.api.calculations import router as calculations_router
from backend.app.api.health import router as health_router
from backend.app.api.real_estate import router as real_estate_router
from backend.app.api.calculation_cases import router as calculation_cases_router
from backend.app.api.user_settings import router as user_settings_router
from backend.app.api.normal_chat import router as normal_chat_router
from backend.app.api.points import router as points_router
from backend.app.api.saved_chats import router as saved_chats_router
from backend.app.api.memories import router as memories_router


app = FastAPI(title="Sync-Lnk API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(calculations_router)
app.include_router(real_estate_router, prefix="/api/v1")
app.include_router(calculation_cases_router, prefix="/api/v1")
app.include_router(user_settings_router, prefix="/api/v1")
app.include_router(normal_chat_router, prefix="/api/v1")
app.include_router(points_router, prefix="/api/v1")
app.include_router(saved_chats_router, prefix="/api/v1")
app.include_router(memories_router, prefix="/api/v1")
