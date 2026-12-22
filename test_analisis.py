"""Controles de conciliación y atribución por canal con SQLite en memoria."""

from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
import sqlite3
import subprocess
import sys
from unittest.mock import patch
import unittest

from analisis import BASE, analizar, leer_canales, main, registros_sql
from pedidos import leer_pedidos


def venta(codigo, centimos):
    return {"id": codigo, "importe_centimos": centimos}


class Analisis(unittest.TestCase):
    def test_nombres_reservados_sin_pasarlos_por_csv(self):
        for nombre in ("Sin asignar", "En conflicto", " Sin asignar "):
            with self.subTest(nombre=nombre), self.assertRaisesRegex(ValueError, "reservado"):
                analizar([venta("A", 500), venta("B", 300)], [("A", nombre)])

    def test_informe_de_ventas(self):
        filas = leer_pedidos(BASE / "ejemplos" / "ventas.json")
        canales = leer_canales(BASE / "ejemplos" / "canales.csv")
        directo, desglose, total = analizar(filas, canales)
        self.assertEqual(directo, (7, 10000))
        self.assertEqual(total, 6000)
        self.assertEqual(desglose, [
            ("En conflicto", 1, 2000), ("Sin asignar", 1, 1500),
            ("Tienda", 1, 500), ("Web", 2, 2000),
        ])

    def test_atribucion_por_pedido_con_importes_iguales(self):
        filas = leer_pedidos(BASE / "ejemplos" / "ventas.json")
        canales = leer_canales(BASE / "ejemplos" / "canales.csv")
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE registros (id TEXT, importe INTEGER)")
            db.execute("CREATE TABLE canales (id TEXT, canal TEXT)")
            db.executemany("INSERT INTO registros VALUES (?, ?)", registros_sql(filas))
            db.executemany("INSERT INTO canales VALUES (?, ?)", canales)
            db.executescript((BASE / "conciliacion.sql").read_text(encoding="utf-8"))
            filas_sql = db.execute(
                "SELECT id, centimos, canal FROM atribucion ORDER BY id"
            ).fetchall()
        self.assertEqual(filas_sql, [
            ("P01", 2000, "Web"), ("P02", 2000, "En conflicto"),
            ("P03", 1500, "Sin asignar"), ("P04", 500, "Tienda"), ("P05", 0, "Web"),
        ])

    def test_comando_reproduce_el_informe(self):
        resultado = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(BASE / "analisis.py")],
            cwd=BASE, capture_output=True, encoding="utf-8", timeout=10,
        )
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        lineas = [" ".join(linea.split()) for linea in resultado.stdout.splitlines()]
        self.assertIn("Cruce directo sin corregir: 7 filas, 100,00 €", lineas)
        self.assertIn("Web 2 20,00 €", lineas)
        self.assertIn("Sin asignar 1 15,00 €", lineas)
        self.assertIn("Total confirmado 5 60,00 €", lineas)

    def test_csv_rechaza_cabecera_y_anchura_incorrectas(self):
        ejemplos = [
            ("id,canal,canal\nA,Web,Tienda", "Cabecera"),
            ("id\nA", "Cabecera"),
            ("id,canal\nA,Web,Tienda", "línea 2"),
            ("id,canal\nA", "línea 2"),
            ('id,canal\nA,"Web', "línea 2"),
        ]
        for texto, mensaje in ejemplos:
            with self.subTest(texto=texto), patch.object(Path, "open", return_value=StringIO(texto)):
                with self.assertRaisesRegex(ValueError, mensaje):
                    leer_canales(Path("canales.csv"))

    def test_csv_impide_confundir_canales_con_estados(self):
        for estado in ("Sin asignar", "En conflicto"):
            texto = f"id,canal\nA, {estado} \n"
            with self.subTest(estado=estado), patch.object(Path, "open", return_value=StringIO(texto)):
                with self.assertRaisesRegex(ValueError, "línea 2.*reservado"):
                    leer_canales(Path("canales.csv"))

    def test_csv_con_campo_vacio_y_espacios(self):
        texto = "id,canal\nA,\n B , Web \n,Web\n"
        with patch.object(Path, "open", return_value=StringIO(texto)):
            self.assertEqual(leer_canales(Path("canales.csv")), [("B", "Web")])

    def test_informe_se_interrumpe_ante_csv_ambiguo(self):
        salida = StringIO()
        with patch("analisis.leer_pedidos", return_value=[]), redirect_stdout(salida):
            with patch.object(Path, "open", return_value=StringIO("id,canal,canal\nA,Web,Tienda")):
                with self.assertRaisesRegex(SystemExit, "No se generó el informe.*Cabecera"):
                    main()
        self.assertEqual(salida.getvalue(), "")

    def test_mismo_precio_en_dos_pedidos_distintos(self):
        filas = [venta("A", 500), venta("B", 500)]
        _, desglose, total = analizar(filas, [("A", "Web"), ("B", "Web")])
        self.assertEqual(total, 1000)
        self.assertEqual(desglose, [("Web", 2, 1000)])

    def test_canal_repetido_no_multiplica_la_venta(self):
        directo, desglose, _ = analizar([venta("A", 250)], [("A", "Web")] * 3)
        self.assertEqual(directo, (3, 750))
        self.assertEqual(desglose, [("Web", 1, 250)])

    def test_conflicto_de_canal_no_elimina_importe_confirmado(self):
        canales = [("A", "Web"), ("A", "Tienda"), ("A", "Web")]
        for orden in (canales, reversed(canales)):
            _, desglose, _ = analizar([venta("A", 150)], orden)
            self.assertEqual(desglose, [("En conflicto", 1, 150)])

    def test_conserva_pedido_gratuito_sin_canal_e_ignora_canal_huerfano(self):
        _, desglose, _ = analizar([venta("A", 0)], [("B", "Tienda")])
        self.assertEqual(desglose, [("Sin asignar", 1, 0)])

    def test_importe_invalido_impide_confirmar_el_id_completo(self):
        for valor in (None, True, False, 2.5, "12", -3):
            with self.subTest(valor=valor):
                filas = [venta("A", 12), venta(" A ", valor), venta("B", 100)]
                self.assertEqual(analizar(filas, [])[1], [("Sin asignar", 1, 100)])

    def test_sin_ventas_confirmadas(self):
        for filas in ([], [venta("A", 1), venta("A", 2)], [None, {}, venta("", 500)]):
            self.assertEqual(analizar(filas, []), ((0, 0), [], 0))


if __name__ == "__main__":
    unittest.main()
