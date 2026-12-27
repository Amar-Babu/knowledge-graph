from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    host: str = "127.0.0.1"
    port: int = 8787

    model_config = {"env_prefix": "KB_UI_"}


settings = Settings()
