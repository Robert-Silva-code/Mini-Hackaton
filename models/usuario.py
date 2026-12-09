from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash
from database.mongo import MongoDBConnection
from models.exceptions import ValidacaoDadosError, RegraNegocioError


class Usuario:
    """Superclasse base para todos os perfis do sistema do refeitório."""

    COLLECTION_NAME = "usuarios"

    def __init__(self, nome: str, matricula: str, senha: str, perfil: str, senha_ja_hash: bool = False):
        self.nome = nome
        self.matricula = matricula
        self._perfil = perfil

        if senha_ja_hash:
            self._senha_hash = senha
        else:
            if not senha or len(senha) < 4:
                raise ValidacaoDadosError("A senha deve ter pelo menos 4 caracteres.")
            self._senha_hash = generate_password_hash(senha)

    # --- Encapsulamento (@property e setters) ---

    @property
    def nome(self) -> str:
        return self._nome

    @nome.setter
    def nome(self, valor: str):
        if not valor or not valor.strip():
            raise ValidacaoDadosError("O nome do usuário não pode ser vazio.")
        self._nome = valor.strip()

    @property
    def matricula(self) -> str:
        return self._matricula

    @matricula.setter
    def matricula(self, valor: str):
        if not valor or not str(valor).strip():
            raise ValidacaoDadosError("A matrícula/SIAPE não pode ser vazia.")
        self._matricula = str(valor).strip()

    @property
    def perfil(self) -> str:
        return self._perfil

    # --- Persistência integrada no MongoDB ---

    def to_dict(self) -> dict:
        return {
            "nome": self._nome,
            "matricula": self._matricula,
            "senha_hash": self._senha_hash,
            "perfil": self._perfil,
        }

    def salvar(self):
        """Insere ou atualiza o usuário diretamente no MongoDB."""
        colecao = MongoDBConnection.get_collection(self.COLLECTION_NAME)
        colecao.update_one(
            {"matricula": self._matricula},
            {"$set": self.to_dict()},
            upsert=True,
        )

    @classmethod
    def buscar_por_matricula(cls, matricula: str):
        """Busca no MongoDB e reconstrói a instância da subclasse correspondente."""
        colecao = MongoDBConnection.get_collection(cls.COLLECTION_NAME)
        doc = colecao.find_one({"matricula": str(matricula).strip()})
        if not doc:
            return None

        perfil = doc.get("perfil")
        if perfil == "estudante":
            return Estudante(
                nome=doc["nome"],
                matricula=doc["matricula"],
                senha=doc["senha_hash"],
                tipo_vinculo=doc.get("tipo_vinculo", "nao_bolsista"),
                vulnerabilidade_social=doc.get("vulnerabilidade_social", False),
                faltas_injustificadas=doc.get("faltas_injustificadas", 0),
                data_desbloqueio=doc.get("data_desbloqueio"),
                senha_ja_hash=True,
            )
        elif perfil == "nutricionista":
            return Nutricionista(
                nome=doc["nome"],
                matricula=doc["matricula"],
                senha=doc["senha_hash"],
                senha_ja_hash=True,
            )
        elif perfil == "funcionario":
            return FuncionarioRefeitorio(
                nome=doc["nome"],
                matricula=doc["matricula"],
                senha=doc["senha_hash"],
                senha_ja_hash=True,
            )
        return None

    @classmethod
    def autenticar(cls, matricula: str, senha: str):
        """Valida login e retorna o objeto do usuário autenticado ou None."""
        colecao = MongoDBConnection.get_collection(cls.COLLECTION_NAME)
        doc = colecao.find_one({"matricula": str(matricula).strip()})
        if doc and check_password_hash(doc["senha_hash"], senha):
            return cls.buscar_por_matricula(matricula)
        return None


class Estudante(Usuario):
    """Subclasse que representa alunos bolsistas e não bolsistas."""

    def __init__(
        self,
        nome: str,
        matricula: str,
        senha: str,
        tipo_vinculo: str,
        vulnerabilidade_social: bool = False,
        faltas_injustificadas: int = 0,
        data_desbloqueio: datetime = None,
        senha_ja_hash: bool = False,
    ):
        super().__init__(nome, matricula, senha, perfil="estudante", senha_ja_hash=senha_ja_hash)
        self.tipo_vinculo = tipo_vinculo
        self._vulnerabilidade_social = bool(vulnerabilidade_social)
        self._faltas_injustificadas = int(faltas_injustificadas)
        self._data_desbloqueio = data_desbloqueio

    @property
    def tipo_vinculo(self) -> str:
        return self._tipo_vinculo

    @tipo_vinculo.setter
    def tipo_vinculo(self, valor: str):
        if valor not in ("bolsista", "nao_bolsista"):
            raise ValidacaoDadosError("O vínculo deve ser 'bolsista' ou 'nao_bolsista'.")
        self._tipo_vinculo = valor

    @property
    def eh_bolsista(self) -> bool:
        return self._tipo_vinculo == "bolsista"

    @property
    def vulnerabilidade_social(self) -> bool:
        return self._vulnerabilidade_social

    @property
    def faltas_injustificadas(self) -> int:
        return self._faltas_injustificadas

    @property
    def data_desbloqueio(self):
        return self._data_desbloqueio

    @property
    def esta_bloqueado(self) -> bool:
        """Verifica se o estudante está dentro do prazo de bloqueio de 30 dias."""
        if self._data_desbloqueio is None:
            return False
        return datetime.now() < self._data_desbloqueio

    def to_dict(self) -> dict:
        dados = super().to_dict()
        dados.update({
            "tipo_vinculo": self._tipo_vinculo,
            "vulnerabilidade_social": self._vulnerabilidade_social,
            "faltas_injustificadas": self._faltas_injustificadas,
            "data_desbloqueio": self._data_desbloqueio,
        })
        return dados

    def registrar_falta(self):
        """
        Incrementa uma falta injustificada. Ao atingir 3 faltas, bloqueia o
        estudante por 30 dias corridos no MongoDB.
        """
        self._faltas_injustificadas += 1
        if self._faltas_injustificadas >= 3:
            self._data_desbloqueio = datetime.now() + timedelta(days=30)
        self.salvar()

    def atualizar_desbloqueio(self, nova_data: datetime | None):
        """
        Permite à nutricionista antecipar a liberação (None ou data passada)
        ou estender o prazo de bloqueio de qualquer aluno.
        """
        self._data_desbloqueio = nova_data
        if nova_data is None or nova_data <= datetime.now():
            self._faltas_injustificadas = 0
        self.salvar()

    def simular_tres_faltas(self):
        """
        Método auxiliar de demonstração/teste: força imediatamente o acúmulo
        de 3 faltas injustificadas e aplica o bloqueio de 30 dias no MongoDB.
        """
        self._faltas_injustificadas = 3
        self._data_desbloqueio = datetime.now() + timedelta(days=30)
        self.salvar()

    @classmethod
    def listar_todos(cls) -> list:
        colecao = MongoDBConnection.get_collection(cls.COLLECTION_NAME)
        docs = colecao.find({"perfil": "estudante"}).sort("nome", 1)
        return [cls.buscar_por_matricula(d["matricula"]) for d in docs]


class Nutricionista(Usuario):
    """Subclasse responsável pela gestão de vagas, cadastros, filas e desbloqueios."""

    def __init__(self, nome: str, matricula: str, senha: str, senha_ja_hash: bool = False):
        super().__init__(nome, matricula, senha, perfil="nutricionista", senha_ja_hash=senha_ja_hash)

    def cadastrar_estudante(
        self,
        nome: str,
        matricula: str,
        senha: str,
        tipo_vinculo: str,
        vulnerabilidade_social: bool = False,
    ) -> Estudante:
        if Usuario.buscar_por_matricula(matricula):
            raise RegraNegocioError(f"Já existe um usuário cadastrado com a matrícula {matricula}.")
        novo_estudante = Estudante(
            nome=nome,
            matricula=matricula,
            senha=senha,
            tipo_vinculo=tipo_vinculo,
            vulnerabilidade_social=vulnerabilidade_social,
        )
        novo_estudante.salvar()
        return novo_estudante

    def cadastrar_funcionario(self, nome: str, matricula: str, senha: str) -> "FuncionarioRefeitorio":
        if Usuario.buscar_por_matricula(matricula):
            raise RegraNegocioError(f"Já existe um usuário cadastrado com a matrícula {matricula}.")
        novo_func = FuncionarioRefeitorio(nome=nome, matricula=matricula, senha=senha)
        novo_func.salvar()
        return novo_func

    def alterar_bloqueio_estudante(self, matricula_estudante: str, nova_data: datetime | None):
        estudante = Usuario.buscar_por_matricula(matricula_estudante)
        if not isinstance(estudante, Estudante):
            raise RegraNegocioError("Estudante não encontrado.")
        estudante.atualizar_desbloqueio(nova_data)


class FuncionarioRefeitorio(Usuario):
    """Subclasse dos servidores/funcionários que operam a portaria do refeitório."""

    def __init__(self, nome: str, matricula: str, senha: str, senha_ja_hash: bool = False):
        super().__init__(nome, matricula, senha, perfil="funcionario", senha_ja_hash=senha_ja_hash)

    @classmethod
    def listar_todos(cls) -> list:
        colecao = MongoDBConnection.get_collection(cls.COLLECTION_NAME)
        docs = colecao.find({"perfil": "funcionario"}).sort("nome", 1)
        return [cls.buscar_por_matricula(d["matricula"]) for d in docs]