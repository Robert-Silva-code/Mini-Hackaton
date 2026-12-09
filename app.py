import os
from datetime import datetime, date
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash
from dotenv import load_dotenv

from models.usuario import Usuario, Estudante, Nutricionista, FuncionarioRefeitorio
from models.operacao_dia import DiaRefeitorio
from models.exceptions import RegraNegocioError

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "chave_padrao_refeitorio_2026")


# --- Seed Inicial (Garante acesso inicial da Nutricionista no MongoDB) ---

def inicializar_sistema():
    """Cria uma nutricionista padrão caso o banco esteja vazio."""
    if not Usuario.buscar_por_matricula("nutri01"):
        nutri_padrao = Nutricionista(
            nome="Dra. Ana Clara (Nutricionista)",
            matricula="nutri01",
            senha="1234",
        )
        nutri_padrao.salvar()


# --- Decorators de Controle de Acesso ---

def login_obrigatorio(perfis_permitidos=None):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            matricula = session.get("matricula")
            perfil = session.get("perfil")
            if not matricula or not perfil:
                flash("Faça login para acessar o sistema.", "erro")
                return redirect(url_for("login"))

            if perfis_permitidos and perfil not in perfis_permitidos:
                flash("Você não tem permissão para acessar esta área.", "erro")
                return redirect(url_for("index"))

            return f(*args, **kwargs)
        return wrapper
    return decorator


def _obter_hora_simulacao(hora_str: str):
    """Converte 'HH:MM' do formulário em datetime de hoje para testes de horário."""
    if not hora_str:
        return None
    try:
        hora, minuto = map(int, hora_str.split(":"))
        return datetime.combine(date.today(), datetime.min.time()).replace(hour=hora, minute=minuto)
    except ValueError:
        return None


# --- Rotas de Autenticação ---

@app.route("/")
def index():
    perfil = session.get("perfil")
    if perfil == "estudante":
        return redirect(url_for("painel_estudante"))
    elif perfil == "nutricionista":
        return redirect(url_for("painel_nutricionista"))
    elif perfil == "funcionario":
        return redirect(url_for("painel_portaria"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        matricula = request.form.get("matricula", "").strip()
        senha = request.form.get("senha", "")

        usuario = Usuario.autenticar(matricula, senha)
        if usuario:
            session["matricula"] = usuario.matricula
            session["nome"] = usuario.nome
            session["perfil"] = usuario.perfil
            flash(f"Bem-vindo(a), {usuario.nome}!", "sucesso")
            return redirect(url_for("index"))
        else:
            flash("Matrícula ou senha inválidos.", "erro")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Sessão encerrada.", "sucesso")
    return redirect(url_for("login"))


# --- Rotas do Estudante ---

@app.route("/estudante")
@login_obrigatorio(perfis_permitidos=["estudante"])
def painel_estudante():
    estudante = Usuario.buscar_por_matricula(session["matricula"])
    dia = DiaRefeitorio()
    dados_dia = dia.obter_dados_dia()

    status_hoje = "sem_solicitacao"
    if estudante.eh_bolsista:
        if estudante.matricula in dados_dia.get("ausencias_bolsistas", []):
            status_hoje = "ausencia_informada"
        else:
            status_hoje = "vaga_garantida"
    else:
        aprovados = [a["matricula"] for a in dados_dia.get("alunos_aprovados", [])]
        espera = [e["matricula"] for e in dados_dia.get("lista_espera", [])]
        if estudante.matricula in aprovados:
            status_hoje = "aprovado"
        elif estudante.matricula in espera:
            posicao = espera.index(estudante.matricula) + 1
            status_hoje = f"lista_espera ({posicao}º na fila)"

    return render_template(
        "painel_estudante.html",
        estudante=estudante,
        dia=dia,
        vagas_restantes=dia.calcular_vagas_imediatas_restantes(),
        vagas_totais=dia.calcular_vagas_totais(),
        status_hoje=status_hoje,
        atendimento_encerrado=dados_dia.get("atendimento_encerrado", False),
    )


@app.route("/estudante/ausencia", methods=["POST"])
@login_obrigatorio(perfis_permitidos=["estudante"])
def estudante_avisar_ausencia():
    estudante = Usuario.buscar_por_matricula(session["matricula"])
    dia = DiaRefeitorio()
    hora_simulada = _obter_hora_simulacao(request.form.get("hora_simulada"))

    try:
        dia.avisar_ausencia_bolsista(estudante, agora=hora_simulada)
        flash("Ausência registrada com sucesso! Sua vaga foi liberada para outro estudante.", "sucesso")
    except RegraNegocioError as e:
        flash(e.mensagem, "erro")

    return redirect(url_for("painel_estudante"))


@app.route("/estudante/solicitar", methods=["POST"])
@login_obrigatorio(perfis_permitidos=["estudante"])
def estudante_solicitar_almoco():
    estudante = Usuario.buscar_por_matricula(session["matricula"])
    dia = DiaRefeitorio()
    hora_simulada = _obter_hora_simulacao(request.form.get("hora_simulada"))

    try:
        resultado = dia.solicitar_almoco(estudante, agora=hora_simulada)
        if resultado == "aprovado":
            flash("Solicitação aprovada! Sua vaga para o almoço de hoje está garantida.", "sucesso")
        else:
            flash("Vagas imediatas esgotadas. Você entrou na lista de espera.", "aviso")
    except RegraNegocioError as e:
        flash(e.mensagem, "erro")

    return redirect(url_for("painel_estudante"))


# --- Rotas da Nutricionista ---

@app.route("/nutricionista")
@login_obrigatorio(perfis_permitidos=["nutricionista"])
def painel_nutricionista():
    dia = DiaRefeitorio()
    dados_dia = dia.obter_dados_dia()
    listas = dia.gerar_listas_portaria()
    estudantes = Estudante.listar_todos()
    funcionarios = FuncionarioRefeitorio.listar_todos()

    return render_template(
        "painel_nutricionista.html",
        dados_dia=dados_dia,
        listas=listas,
        estudantes=estudantes,
        funcionarios=funcionarios,
    )


@app.route("/nutricionista/vagas_extras", methods=["POST"])
@login_obrigatorio(perfis_permitidos=["nutricionista"])
def nutri_definir_vagas():
    dia = DiaRefeitorio()
    try:
        qtd = int(request.form.get("vagas_extras", 0))
        dia.definir_vagas_extras(qtd)
        flash(f"Vagas extras atualizadas para {qtd}.", "sucesso")
    except (ValueError, RegraNegocioError) as e:
        flash(getattr(e, "mensagem", "Valor inválido para vagas extras."), "erro")
    return redirect(url_for("painel_nutricionista"))


@app.route("/nutricionista/cadastrar_usuario", methods=["POST"])
@login_obrigatorio(perfis_permitidos=["nutricionista"])
def nutri_cadastrar_usuario():
    nutri = Usuario.buscar_por_matricula(session["matricula"])
    tipo_cadastro = request.form.get("tipo_cadastro")
    nome = request.form.get("nome", "")
    matricula = request.form.get("matricula", "")
    senha = request.form.get("senha", "")

    try:
        if tipo_cadastro == "funcionario":
            nutri.cadastrar_funcionario(nome, matricula, senha)
            flash(f"Funcionário {nome} cadastrado com sucesso!", "sucesso")
        else:
            vulnerabilidade = request.form.get("vulnerabilidade_social") == "on"
            nutri.cadastrar_estudante(
                nome=nome,
                matricula=matricula,
                senha=senha,
                tipo_vinculo=tipo_cadastro,  # 'bolsista' ou 'nao_bolsista'
                vulnerabilidade_social=vulnerabilidade,
            )
            flash(f"Estudante {nome} ({tipo_cadastro}) cadastrado com sucesso!", "sucesso")
    except RegraNegocioError as e:
        flash(e.mensagem, "erro")

    return redirect(url_for("painel_nutricionista"))


@app.route("/nutricionista/promover_fila", methods=["POST"])
@login_obrigatorio(perfis_permitidos=["nutricionista"])
def nutri_promover_fila():
    dia = DiaRefeitorio()
    matricula_promover = request.form.get("matricula_promover")
    matricula_recusar = request.form.get("matricula_recusar") or None

    try:
        dia.promover_da_lista_espera(matricula_promover, matricula_recusar)
        flash("Remanejamento da lista de espera realizado com sucesso!", "sucesso")
    except RegraNegocioError as e:
        flash(e.mensagem, "erro")

    return redirect(url_for("painel_nutricionista"))


@app.route("/nutricionista/desbloqueio", methods=["POST"])
@login_obrigatorio(perfis_permitidos=["nutricionista"])
def nutri_alterar_desbloqueio():
    nutri = Usuario.buscar_por_matricula(session["matricula"])
    matricula_estudante = request.form.get("matricula_estudante")
    nova_data_str = request.form.get("nova_data", "").strip()

    try:
        if not nova_data_str:
            nova_data = None  # Liberação imediata
        else:
            nova_data = datetime.strptime(nova_data_str, "%Y-%m-%d").replace(hour=23, minute=59)

        nutri.alterar_bloqueio_estudante(matricula_estudante, nova_data)
        flash("Situação de bloqueio do estudante atualizada!", "sucesso")
    except (ValueError, RegraNegocioError) as e:
        flash(getattr(e, "mensagem", "Data inválida."), "erro")

    return redirect(url_for("painel_nutricionista"))

@app.route("/nutricionista/simular_bloqueio/<matricula>", methods=["POST"])
@login_obrigatorio(perfis_permitidos=["nutricionista"])
def nutri_simular_bloqueio(matricula):
    estudante = Usuario.buscar_por_matricula(matricula)
    if isinstance(estudante, Estudante):
        estudante.simular_tres_faltas()
        flash(
            f"Teste aplicado: {estudante.nome} recebeu 3 faltas e foi bloqueado por 30 dias.",
            "aviso",
        )
    return redirect(url_for("painel_nutricionista"))


# --- Rotas da Portaria / Entrada do Refeitório ---

@app.route("/portaria")
@login_obrigatorio(perfis_permitidos=["funcionario", "nutricionista"])
def painel_portaria():
    dia = DiaRefeitorio()
    listas = dia.gerar_listas_portaria()
    return render_template("portaria.html", dia=dia, listas=listas)


@app.route("/portaria/presenca", methods=["POST"])
@login_obrigatorio(perfis_permitidos=["funcionario", "nutricionista"])
def portaria_registrar_presenca():
    dia = DiaRefeitorio()
    matricula = request.form.get("matricula")
    vindo_da_reserva = request.form.get("vindo_da_reserva") == "true"

    try:
        dia.registrar_presenca(matricula, vindo_da_reserva=vindo_da_reserva)
        flash(f"Presença confirmada para a matrícula {matricula}.", "sucesso")
    except RegraNegocioError as e:
        flash(e.mensagem, "erro")

    return redirect(url_for("painel_portaria"))


@app.route("/portaria/encerrar", methods=["POST"])
@login_obrigatorio(perfis_permitidos=["funcionario", "nutricionista"])
def portaria_encerrar_dia():
    dia = DiaRefeitorio()
    try:
        faltas = dia.encerrar_atendimento()
        flash(
            f"Atendimento encerrado! {faltas} falta(s) injustificada(s) contabilizada(s).",
            "aviso",
        )
    except RegraNegocioError as e:
        flash(e.mensagem, "erro")

    return redirect(url_for("painel_portaria"))

@app.route("/portaria/reiniciar", methods=["POST"])
@login_obrigatorio(perfis_permitidos=["funcionario", "nutricionista"])
def portaria_reiniciar_dia():
    dia = DiaRefeitorio()
    dia.reiniciar_atendimento()
    flash("Atendimento do dia reiniciado e listas zeradas para novos testes!", "sucesso")
    return redirect(url_for("painel_portaria"))


if __name__ == "__main__":
    inicializar_sistema()
    app.run(debug=True)