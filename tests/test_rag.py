from app.config import DIR_DOCUMENTOS
from app.schemas import Cita, Fragmento
from app.tools.rag_tool import fusionar, leer_documento, trocear, verificar_citas

TEXTO = " ".join(f"palabra{i}" for i in range(500))


def test_trocear_respeta_tamano_y_no_corta_palabras():
    trozos = trocear(TEXTO)
    palabras = set(TEXTO.split())
    assert all(len(t) <= 800 for t in trozos)
    assert all(set(t.split()) <= palabras for t in trozos)
    assert {p for t in trozos for p in t.split()} == palabras


def test_trocear_solapa():
    trozos = trocear(TEXTO)
    for a, b in zip(trozos, trozos[1:], strict=False):
        comun = b[: b.index(a.split()[-1]) + len(a.split()[-1])]
        assert a.endswith(comun)
        assert 50 <= len(comun) <= 100


def test_trocear_casos_limite():
    assert trocear("") == []
    assert trocear("  corto \n texto ") == ["corto texto"]
    assert "".join(trocear("x" * 2000, 800, 0)) == "x" * 2000


def test_cada_trozo_conoce_su_pagina():
    trozos = leer_documento(DIR_DOCUMENTOS / "politica_devoluciones.pdf")
    paginas = {p for _, p, texto in trozos if "30 días naturales" in texto}
    assert paginas == {2}
    assert {d for d, _, _ in trozos} == {"Política de devoluciones"}


def test_rrf_premia_lo_que_sale_en_las_dos_listas():
    assert list(fusionar([1, 2, 3], [4, 2, 5]))[0] == 2
    assert fusionar([], []) == {}


def test_solo_valen_las_citas_recuperadas():
    fragmento = Fragmento(
        id=1, documento="Garantía", pagina=2, texto="La garantía es de 12 meses.", puntuacion=1
    )
    buena = Cita(documento="Garantía", pagina=2, fragmento="la garantía es de 12  meses")
    otra_pagina = buena.model_copy(update={"pagina": 3})
    inventada = buena.model_copy(update={"fragmento": "La garantía es de 24 meses."})
    vacia = buena.model_copy(update={"fragmento": " "})
    assert verificar_citas([buena, otra_pagina, inventada, vacia], [fragmento]) == [buena]
