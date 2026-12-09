import os
from dotenv import load_dotenv
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure

# Carrega as variáveis do arquivo .env
load_dotenv()


class MongoDBConnection:
    _client = None
    _db = None

    @classmethod
    def get_db(cls):
        """Retorna a instância do banco de dados MongoDB."""
        if cls._db is None:
            mongo_uri = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
            db_name = os.getenv("MONGO_DB_NAME", "refeitorio_campus")

            try:
                cls._client = MongoClient(mongo_uri, serverSelectionTimeoutMS=5000)
                # Testa se o servidor MongoDB está realmente acessível
                cls._client.admin.command("ping")
                cls._db = cls._client[db_name]
            except ConnectionFailure as erro:
                raise ConnectionError(
                    f"Não foi possível conectar ao MongoDB em '{mongo_uri}': {erro}"
                )

        return cls._db

    @classmethod
    def get_collection(cls, nome_colecao: str):
        """Atalho para acessar diretamente uma coleção (ex: 'usuarios', 'operacoes_diarias')."""
        db = cls.get_db()
        return db[nome_colecao]