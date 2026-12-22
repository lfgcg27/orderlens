"""OrderLens · Conciliación de pedidos en euros. Solo se calcula el total de lotes completos."""

import argparse
import json
from pathlib import Path


def conciliar(filas: list) -> dict:
    """Agrupa por ID antes de sumar. Una fila posterior puede invalidar otra."""
    if not isinstance(filas, list):
        raise ValueError("Se esperaba una lista JSON de pedidos.")

    importes = {}
    sin_id = []
    invalidos = set()
    duplicados = 0

    for posicion, fila in enumerate(filas, start=1):
        codigo = fila.get("id") if isinstance(fila, dict) else None
        if not isinstance(codigo, str) or not codigo.strip():
            sin_id.append(posicion)
            continue

        codigo = codigo.strip()
        valores = importes.setdefault(codigo, set())
        importe = fila.get("importe_centimos")
        # En Python, True y False también son instancias de int.
        if type(importe) is not int or importe < 0:
            invalidos.add(codigo)
        elif importe in valores:
            duplicados += 1
        else:
            valores.add(importe)

    confirmados = {}
    revision = {}
    for codigo in sorted(importes):
        valores = importes[codigo]
        motivos = []
        if codigo in invalidos:
            motivos.append("importe ausente o inválido")
        if len(valores) > 1:
            motivos.append("importes distintos")
        if motivos:
            revision[codigo] = {"motivos": motivos, "importes_centimos": sorted(valores)}
        else:
            # Todos los registros del pedido coinciden en un único importe.
            confirmados[codigo] = next(iter(valores))

    return {
        "filas": len(filas),
        "confirmados": confirmados,
        "total_centimos": sum(confirmados.values()),
        "duplicados": duplicados,
        "revision": revision,
        "filas_sin_id": sin_id,
    }


def euros(centimos: int) -> str:
    enteros, resto = divmod(centimos, 100)
    return f"{enteros},{resto:02d} €"


def informe(resumen: dict) -> str:
    confirmados = resumen["confirmados"]
    revision = resumen["revision"]
    total = resumen["total_centimos"]
    lineas = [
        f"Filas recibidas: {resumen['filas']} | Repeticiones: {resumen['duplicados']}",
        f"Pedidos confirmados: {len(confirmados)} | Total: {euros(total)} ({total} céntimos)",
    ]
    for codigo, importe in confirmados.items():
        lineas.append(f"  {codigo}  {euros(importe)}")
    lineas.append(f"Pedidos en revisión: {len(revision)}")
    for codigo, caso in revision.items():
        valores = ", ".join(euros(v) for v in caso["importes_centimos"])
        detalle = f" ({valores})" if valores else ""
        lineas.append(f"  {codigo}  {', '.join(caso['motivos'])}{detalle}")
    if resumen["filas_sin_id"]:
        lineas.append(f"Filas sin ID válido: {resumen['filas_sin_id']}")
    return "\n".join(lineas)


def decodificar_lote(contenido: str | bytes) -> list:
    """Evita que el lector JSON descarte silenciosamente un campo repetido."""
    def claves_unicas(pares):
        objeto = {}
        for clave, valor in pares:
            if clave in objeto:
                raise ValueError(f"Clave duplicada en el JSON: {clave!r}.")
            objeto[clave] = valor
        return objeto

    def rechazar_constante(valor):
        raise ValueError(f"Constante inválida en el JSON: {valor}.")

    filas = json.loads(contenido, object_pairs_hook=claves_unicas,
                       parse_constant=rechazar_constante)
    if not isinstance(filas, list):
        raise ValueError("Se esperaba una lista JSON de pedidos.")
    return filas


def leer_pedidos(ruta: Path) -> list:
    return decodificar_lote(ruta.read_text(encoding="utf-8-sig"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archivo", type=Path, help="Lote completo en formato JSON")
    parser.add_argument("--json", action="store_true", help="Mostrar el resultado en JSON")
    args = parser.parse_args()
    try:
        resumen = conciliar(leer_pedidos(args.archivo))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    # Los escapes JSON conservan los ID al redirigir la salida en Windows.
    print(json.dumps(resumen, indent=2) if args.json else informe(resumen))


if __name__ == "__main__":
    main()
