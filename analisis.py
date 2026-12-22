"""OrderLens · Contrasta Python y SQLite y comprueba la atribución de ventas a canales."""

from contextlib import closing
import csv
from pathlib import Path
import sqlite3

from pedidos import conciliar, euros, leer_pedidos


BASE = Path(__file__).parent
CANALES_RESERVADOS = {"Sin asignar", "En conflicto"}


def registros_sql(filas):
    """Normaliza los tipos JSON antes de que SQLite convierta True en 1."""
    for fila in filas:
        codigo = fila.get("id") if isinstance(fila, dict) else None
        if not isinstance(codigo, str) or not codigo.strip():
            continue
        importe = fila.get("importe_centimos")
        if type(importe) is not int or importe < 0:
            importe = None
        yield codigo.strip(), importe


def validar_canales(canales):
    """Impide que un canal real se confunda con un estado de revisión."""
    for numero, (codigo, canal) in enumerate(canales, 1):
        if canal.strip() in CANALES_RESERVADOS:
            raise ValueError(f"Canal {numero}. Nombre de canal reservado: {canal}.")
        yield codigo, canal


def analizar(filas, canales):
    resumen = conciliar(filas)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE registros (id TEXT NOT NULL, importe INTEGER)")
        db.execute("CREATE TABLE canales (id TEXT NOT NULL, canal TEXT NOT NULL)")
        db.executemany("INSERT INTO registros VALUES (?, ?)", registros_sql(filas))
        db.executemany("INSERT INTO canales VALUES (?, ?)", validar_canales(canales))
        db.executescript((BASE / "conciliacion.sql").read_text(encoding="utf-8"))

        # Verificar los pedidos individuales evita ocultar errores que se compensan.
        confirmados = dict(db.execute("SELECT id, centimos FROM confirmados"))
        if confirmados != resumen["confirmados"]:
            raise ValueError("Python y SQL discrepan en los pedidos confirmados.")

        directo = db.execute(
            "SELECT COUNT(*), COALESCE(SUM(centimos), 0) FROM cruce_directo"
        ).fetchone()
        desglose = db.execute("""
            SELECT canal, COUNT(*), SUM(centimos)
            FROM atribucion GROUP BY canal ORDER BY canal
        """).fetchall()

    cantidad = sum(n for _, n, _ in desglose)
    total = sum(importe for _, _, importe in desglose)
    if cantidad != len(confirmados) or total != resumen["total_centimos"]:
        raise ValueError("El reparto por canales altera los pedidos o el importe.")
    return directo, desglose, total


def leer_canales(ruta):
    """Lee id y canal, con un diagnóstico si una fila tiene otra estructura."""
    canales = []
    with ruta.open(encoding="utf-8-sig", newline="") as archivo:
        lector = csv.reader(archivo, strict=True)
        try:
            if next(lector, None) != ["id", "canal"]:
                raise ValueError("Cabecera de canales inválida. Se esperaba id,canal.")
            for fila in lector:
                if len(fila) != 2:
                    raise ValueError(f"CSV de canales, línea {lector.line_num}. "
                                     "Se esperaban dos columnas.")
                codigo, canal = (campo.strip() for campo in fila)
                if not codigo or not canal:
                    continue
                if canal in CANALES_RESERVADOS:
                    raise ValueError(f"CSV de canales, línea {lector.line_num}. "
                                     f"Nombre de canal reservado: {canal}.")
                canales.append((codigo, canal))
        except csv.Error as error:
            raise ValueError(f"CSV de canales inválido cerca de la línea {lector.line_num}. "
                             f"{error}") from error
    return canales


def main():
    try:
        filas = leer_pedidos(BASE / "ejemplos" / "ventas.json")
        canales = leer_canales(BASE / "ejemplos" / "canales.csv")
        (n, bruto), desglose, total = analizar(filas, canales)
    except (OSError, ValueError, OverflowError, sqlite3.Error) as error:
        raise SystemExit(f"No se generó el informe. {error}") from error
    print(f"Cruce directo sin corregir: {n} filas, {euros(bruto)}")
    print(f"Exceso por coincidencias múltiples: {euros(bruto - total)}\n")
    print(f"{'Canal':<18}{'Pedidos':>8}{'Importe':>14}")
    for canal, cantidad, centimos in desglose:
        print(f"{canal:<18}{cantidad:>8}{euros(centimos):>14}")
    print("-" * 40)
    print(f"{'Total confirmado':<18}{sum(n for _, n, _ in desglose):>8}{euros(total):>14}")
    print("Python y SQL coinciden en los importes confirmados por pedido.")
    print("El reparto por canales conserva el número de pedidos y el total.")


if __name__ == "__main__":
    main()
