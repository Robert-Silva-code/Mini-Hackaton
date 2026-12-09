from datetime import datetime, time, date
from database.mongo import MongoDBConnection
from models.usuario import Estudante, Usuario
from models.exceptions import (
    EstudanteBloqueadoError,
    HorarioInvalidoError,
    OperacaoDuplicadaError,
    RegraNegocioError,
    ValidacaoDadosError,
)


class DiaRefeitorio:
    """
    Classe de domínio responsável pelo controle diário de vagas, ausências,
    solicitações, lista de espera, portaria e encerramento do refeitório.
    """

    COLLECTION_NAME = "operacoes_diarias"
    HORA_CORTE = time(10, 0)  # 10h00 em ponto

    def __init__(self, data_str: str = None):
        self._data_str = data_str or date.today().isoformat()
        self._garantir_documento_dia()

    @property
    def data_str(self) -> str:
        return self._data_str

    def _colecao(self):
        return MongoDBConnection.get_collection(self.COLLECTION_NAME)

    def _garantir_documento_dia(self):
        """Cria o documento do dia no MongoDB caso ainda não exista."""
        colecao = self._colecao()
        if not colecao.find_one({"data": self._data_str}):
            colecao.insert_one({
                "data": self._data_str,
                "vagas_extras": 0,
                "ausencias_bolsistas": [],   # Lista de matrículas de bolsistas que avisaram ausência
                "alunos_aprovados": [],      # Lista de dicts: {"matricula": ..., "timestamp": ...}
                "lista_espera": [],          # Lista de dicts: {"matricula": ..., "timestamp": ...}
                "presencas_confirmadas": [], # Lista de matrículas que compareceram ao refeitório
                "atendimento_encerrado": False,
            })

    def obter_dados_dia(self) -> dict:
        """Lê o estado atual atualizado diretamente do MongoDB."""
        return self._colecao().find_one({"data": self._data_str})

    def _verificar_atendimento_aberto(self, doc: dict):
        if doc.get("atendimento_encerrado"):
            raise RegraNegocioError("O atendimento do refeitório para este dia já foi encerrado.")

    # --- Regras da Nutricionista ---

    def definir_vagas_extras(self, quantidade: int):
        """Define a quantidade adicional de vagas extras informada pela nutricionista."""
        if quantidade < 0:
            raise ValidacaoDadosError("A quantidade de vagas extras não pode ser negativa.")
        doc = self.obter_dados_dia()
        self._verificar_atendimento_aberto(doc)

        self._colecao().update_one(
            {"data": self._data_str},
            {"$set": {"vagas_extras": int(quantidade)}},
        )
        # Se aumentou vagas extras após as 10h, promove automaticamente da fila de espera
        self._preencher_vagas_remanescentes()

    def _preencher_vagas_remanescentes(self):
        """Move estudantes da lista de espera para aprovados caso surjam novas vagas."""
        doc = self.obter_dados_dia()
        vagas_disponiveis = self.calcular_vagas_imediatas_restantes()
        lista_espera = doc.get("lista_espera", [])

        if vagas_disponiveis > 0 and lista_espera:
            # Ordena por timestamp para garantir ordem de chegada
            lista_espera.sort(key=lambda item: item["timestamp"])
            promovidos = lista_espera[:vagas_disponiveis]
            restante_fila = lista_espera[vagas_disponiveis:]

            self._colecao().update_one(
                {"data": self._data_str},
                {
                    "$push": {"alunos_aprovados": {"$each": promovidos}},
                    "$set": {"lista_espera": restante_fila},
                },
            )

    def promover_da_lista_espera(self, matricula_promover: str, matricula_recusar: str = None):
        """
        Permite à nutricionista recusar a solicitação de um aluno aprovado
        para aprovar e promover outro estudante da lista de espera (priorizando
        vulnerabilidade social). Se houver vaga sobrando, também permite promover diretamente.
        """
        doc = self.obter_dados_dia()
        self._verificar_atendimento_aberto(doc)

        lista_espera = doc.get("lista_espera", [])
        aprovados = doc.get("alunos_aprovados", [])

        item_espera = next((i for i in lista_espera if i["matricula"] == matricula_promover), None)
        if not item_espera:
            raise RegraNegocioError("O estudante selecionado não está na lista de espera.")

        if matricula_recusar:
            item_aprovado = next((i for i in aprovados if i["matricula"] == matricula_recusar), None)
            if not item_aprovado:
                raise RegraNegocioError("O estudante a ser substituído não está na lista de aprovados.")

            # Remove o recusado dos aprovados e o promovido da lista de espera
            self._colecao().update_one(
                {"data": self._data_str},
                {
                    "$pull": {
                        "alunos_aprovados": {"matricula": matricula_recusar},
                        "lista_espera": {"matricula": matricula_promover},
                    }
                },
            )
            # Insere o promovido nos aprovados
            self._colecao().update_one(
                {"data": self._data_str},
                {"$push": {"alunos_aprovados": item_espera}},
            )
        else:
            if self.calcular_vagas_imediatas_restantes() <= 0:
                raise RegraNegocioError(
                    "Não há vagas livres. Selecione um aluno aprovado para substituir."
                )
            self._colecao().update_one(
                {"data": self._data_str},
                {
                    "$pull": {"lista_espera": {"matricula": matricula_promover}},
                    "$push": {"alunos_aprovados": item_espera},
                },
            )

    # --- Regras dos Estudantes (Bolsistas e Não Bolsistas) ---

    def avisar_ausencia_bolsista(self, estudante: Estudante, agora: datetime = None):
        """
        Bolsista informa ausência antes das 10h00 para evitar desperdício
        e liberar automaticamente +1 vaga para não bolsistas.
        """
        if not estudante.eh_bolsista:
            raise RegraNegocioError("Apenas estudantes bolsistas precisam informar ausência.")

        agora = agora or datetime.now()
        if agora.time() >= self.HORA_CORTE:
            raise HorarioInvalidoError(
                "O prazo para bolsistas informarem ausência encerra às 10h00."
            )

        doc = self.obter_dados_dia()
        self._verificar_atendimento_aberto(doc)

        if estudante.matricula in doc.get("ausencias_bolsistas", []):
            raise OperacaoDuplicadaError("Você já informou ausência para o almoço de hoje.")

        self._colecao().update_one(
            {"data": self._data_str},
            {"$push": {"ausencias_bolsistas": estudante.matricula}},
        )

    def solicitar_almoco(self, estudante: Estudante, agora: datetime = None) -> str:
        """
        Não bolsista solicita almoço a partir das 10h00.
        Retorna 'aprovado' ou 'lista_espera'.
        """
        if estudante.eh_bolsista:
            raise RegraNegocioError(
                "Estudantes bolsistas já possuem direito garantido diariamente sem solicitação."
            )

        if estudante.esta_bloqueado:
            data_fmt = estudante.data_desbloqueio.strftime("%d/%m/%Y")
            raise EstudanteBloqueadoError(data_fmt)

        agora = agora or datetime.now()
        if agora.time() < self.HORA_CORTE:
            raise HorarioInvalidoError(
                "As solicitações de almoço abrem somente às 10h00 em ponto."
            )

        doc = self.obter_dados_dia()
        self._verificar_atendimento_aberto(doc)

        matriculas_aprovadas = [a["matricula"] for a in doc.get("alunos_aprovados", [])]
        matriculas_espera = [e["matricula"] for e in doc.get("lista_espera", [])]

        if estudante.matricula in matriculas_aprovadas or estudante.matricula in matriculas_espera:
            raise OperacaoDuplicadaError("Você já realizou uma solicitação para o almoço de hoje.")

        registro = {
            "matricula": estudante.matricula,
            "timestamp": agora.isoformat(),
        }

        vagas_restantes = self.calcular_vagas_imediatas_restantes()

        if vagas_restantes > 0:
            self._colecao().update_one(
                {"data": self._data_str},
                {"$push": {"alunos_aprovados": registro}},
            )
            return "aprovado"
        else:
            self._colecao().update_one(
                {"data": self._data_str},
                {"$push": {"lista_espera": registro}},
            )
            return "lista_espera"

    def calcular_vagas_totais(self) -> int:
        doc = self.obter_dados_dia()
        return len(doc.get("ausencias_bolsistas", [])) + int(doc.get("vagas_extras", 0))

    def calcular_vagas_imediatas_restantes(self) -> int:
        doc = self.obter_dados_dia()
        totais = self.calcular_vagas_totais()
        ocupadas = len(doc.get("alunos_aprovados", []))
        return max(0, totais - ocupadas)

    # --- Regras da Portaria / Entrada do Refeitório ---

    def gerar_listas_portaria(self) -> dict:
        """
        Retorna as 3 relações organizadas exigidas na entrada do refeitório:
        1. alunos_fixos (bolsistas ativos que não informaram ausência)
        2. alunos_dia (não bolsistas com vaga confirmada)
        3. cadastro_reserva (lista de espera)
        """
        doc = self.obter_dados_dia()
        ausencias = set(doc.get("ausencias_bolsistas", []))
        presencas = set(doc.get("presencas_confirmadas", []))

        todos_estudantes = Estudante.listar_todos()
        mapa_estudantes = {e.matricula: e for e in todos_estudantes}

        alunos_fixos = [
            e for e in todos_estudantes
            if e.eh_bolsista and e.matricula not in ausencias and not e.esta_bloqueado
        ]

        alunos_dia = [
            mapa_estudantes[item["matricula"]]
            for item in doc.get("alunos_aprovados", [])
            if item["matricula"] in mapa_estudantes
        ]

        cadastro_reserva = [
            mapa_estudantes[item["matricula"]]
            for item in sorted(doc.get("lista_espera", []), key=lambda x: x["timestamp"])
            if item["matricula"] in mapa_estudantes
        ]

        return {
            "alunos_fixos": alunos_fixos,
            "alunos_dia": alunos_dia,
            "cadastro_reserva": cadastro_reserva,
            "presencas_confirmadas": presencas,
            "vagas_totais": self.calcular_vagas_totais(),
            "vagas_restantes": self.calcular_vagas_imediatas_restantes(),
            "atendimento_encerrado": doc.get("atendimento_encerrado", False),
        }

    def registrar_presenca(self, matricula: str, vindo_da_reserva: bool = False):
        """
        Registra a presença na entrada do refeitório.
        Se o aluno vier do cadastro de reserva por disponibilidade no momento,
        ele é promovido para alunos_aprovados e tem sua presença confirmada.
        """
        doc = self.obter_dados_dia()
        self._verificar_atendimento_aberto(doc)

        if vindo_da_reserva:
            item_espera = next(
                (i for i in doc.get("lista_espera", []) if i["matricula"] == matricula), None
            )
            if not item_espera:
                raise RegraNegocioError("Estudante não encontrado no cadastro de reserva.")

            self._colecao().update_one(
                {"data": self._data_str},
                {
                    "$pull": {"lista_espera": {"matricula": matricula}},
                    "$push": {"alunos_aprovados": item_espera},
                },
            )

        self._colecao().update_one(
            {"data": self._data_str},
            {"$addToSet": {"presencas_confirmadas": matricula}},
        )

    def encerrar_atendimento(self) -> int:
        """
        Encerra o atendimento do dia e contabiliza falta injustificada para todo
        aluno que possuía vaga garantida (bolsista ativo ou aprovado do dia) e
        não compareceu. Retorna a quantidade de faltas aplicadas.
        """
        doc = self.obter_dados_dia()
        self._verificar_atendimento_aberto(doc)

        listas = self.gerar_listas_portaria()
        presentes = listas["presencas_confirmadas"]
        com_vaga_garantida = listas["alunos_fixos"] + listas["alunos_dia"]

        faltas_aplicadas = 0
        for estudante in com_vaga_garantida:
            if estudante.matricula not in presentes:
                estudante.registrar_falta()
                faltas_aplicadas += 1

        self._colecao().update_one(
            {"data": self._data_str},
            {"$set": {"atendimento_encerrado": True}},
        )
        return faltas_aplicadas

    def reiniciar_atendimento(self):
        """
        Método auxiliar de teste: reabre o atendimento do dia e zera as
        ausências, vagas extras, solicitações, fila e presenças no MongoDB.
        """
        self._colecao().update_one(
            {"data": self._data_str},
            {
                "$set": {
                    "vagas_extras": 0,
                    "ausencias_bolsistas": [],
                    "alunos_aprovados": [],
                    "lista_espera": [],
                    "presencas_confirmadas": [],
                    "atendimento_encerrado": False,
                }
            },
        )