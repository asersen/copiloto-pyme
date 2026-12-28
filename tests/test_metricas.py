from evals.metricas import campos_correctos, contiene_datos, mismas_filas


def test_mismas_filas():
    esperadas = [["Ana", 10.04], ["Luis", 20.0]]
    assert mismas_filas(esperadas, [[20, 7, "luis"], [10.0, 8, "Ana"]])
    assert not mismas_filas(esperadas, [["Luis", 20], ["Ana", 10]], orden=True)
    assert not mismas_filas(esperadas, [["Ana", 20], ["Luis", 10]])  # emparejadas al revés
    assert not mismas_filas(esperadas, esperadas[:1])
    assert mismas_filas([["a", 1], ["b", 1]], [[1, 1, "a"], [1, 1, "b"]])


def test_contiene_datos():
    assert contiene_datos("Son 30 días.", ["30"])
    assert not contiene_datos("Son 300 días.", ["30"])
    assert not contiene_datos("Son 1.500 euros.", ["500"])
    assert contiene_datos("Un 1 % al día, máximo 10%", [["1%", "1 %"], ["10%"]])


def test_campos_correctos():
    base = {"nif": "B-123", "total": 10.0, "vence": None, "desglose_iva": [{"tipo": 21, "base": 1}]}
    otra = {
        "nif": "b123", "total": "10.00", "vence": "2026-01-01",
        "desglose_iva": [{"tipo": "21", "base": "1.0"}],
    }  # fmt: skip
    r = campos_correctos(base, otra, ["nif", "total", "vence", "desglose_iva"])
    assert r == {"nif": True, "total": True, "vence": False, "desglose_iva": True}
