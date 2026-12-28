"""Validación de NIF españoles (DNI, NIE y CIF) con su carácter de control."""

import re

LETRAS_DNI = "TRWAGMYFPDXBNJZSQVHLCKE"
LETRAS_CIF = "JABCDEFGHI"
CIF_CON_LETRA = "KPQRSNW"  # entidades cuyo control es siempre una letra
CIF_CON_NUMERO = "ABEH"  # entidades cuyo control es siempre un número


def normalizar_nif(nif: str) -> str:
    """Quita espacios, guiones y puntos, y el prefijo ES de los NIF-IVA."""
    limpio = re.sub(r"[\s.\-/]", "", nif).upper()
    return limpio[2:] if re.fullmatch(r"ES[A-Z0-9]{9}", limpio) else limpio


def control_cif(siete_digitos: str) -> int:
    """Dígito de control de un CIF a partir de sus siete dígitos centrales."""
    pares = sum(int(d) for d in siete_digitos[1::2])
    impares = sum(sum(divmod(int(d) * 2, 10)) for d in siete_digitos[0::2])
    return (10 - (pares + impares) % 10) % 10


def nif_valido(nif: str) -> bool:
    nif = normalizar_nif(nif)
    if re.fullmatch(r"\d{8}[A-Z]", nif):
        return nif[-1] == LETRAS_DNI[int(nif[:8]) % 23]
    if re.fullmatch(r"[XYZ]\d{7}[A-Z]", nif):
        return nif[-1] == LETRAS_DNI[int(str("XYZ".index(nif[0])) + nif[1:8]) % 23]
    if re.fullmatch(r"[ABCDEFGHJKLMNPQRSUVW]\d{7}[0-9A-J]", nif):
        digito = control_cif(nif[1:8])
        if nif[0] in CIF_CON_LETRA:
            return nif[-1] == LETRAS_CIF[digito]
        if nif[0] in CIF_CON_NUMERO:
            return nif[-1] == str(digito)
        return nif[-1] in (str(digito), LETRAS_CIF[digito])
    return False
