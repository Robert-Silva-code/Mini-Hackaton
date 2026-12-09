class RegraNegocioError(Exception):
    """
    Exceção base para todas as regras de negócio do refeitório.
    Permite que a interface web (Flask) capture qualquer erro de domínio
    e exiba uma mensagem amigável ao usuário.
    """
    def __init__(self, mensagem: str):
        self.mensagem = mensagem
        super().__init__(self.mensagem)


class EstudanteBloqueadoError(RegraNegocioError):
    """
    Disparada quando um estudante com 3 faltas injustificadas tenta
    solicitar almoço dentro do período de bloqueio (30 dias corridos).
    """
    def __init__(self, data_desbloqueio: str):
        mensagem = (
            f"Acesso negado: você possui 3 faltas injustificadas e está bloqueado "
            f"para solicitar refeições até {data_desbloqueio}."
        )
        super().__init__(mensagem)


class HorarioInvalidoError(RegraNegocioError):
    """
    Disparada quando:
    - Um bolsista tenta avisar ausência às 10h00 ou depois.
    - Um não bolsista tenta solicitar almoço antes das 10h00.
    """
    def __init__(self, mensagem: str):
        super().__init__(mensagem)


class OperacaoDuplicadaError(RegraNegocioError):
    """
    Disparada quando um aluno tenta solicitar vaga duas vezes no mesmo dia
    ou registrar ausência repetida.
    """
    def __init__(self, mensagem: str):
        super().__init__(mensagem)


class ValidacaoDadosError(RegraNegocioError):
    """
    Disparada nos setters (@property) das classes de domínio quando
    atributos obrigatórios (matrícula, nome, quantidade de vagas) são inválidos.
    """
    def __init__(self, mensagem: str):
        super().__init__(mensagem)