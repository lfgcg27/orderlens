-- Cada fila de entrada representa una observación, no necesariamente una venta.
-- COUNT(importe) ignora los NULL. Exigimos que todas las filas tengan importe.
CREATE VIEW confirmados AS
SELECT id, MIN(importe) AS centimos
FROM registros
GROUP BY id
HAVING COUNT(importe) = COUNT(*) AND COUNT(DISTINCT importe) = 1;

-- Comparación deliberadamente incorrecta. Una venta se repite por cada coincidencia.
CREATE VIEW cruce_directo AS
SELECT p.id, p.centimos, c.canal
FROM confirmados AS p
LEFT JOIN canales AS c ON c.id = p.id;

-- Política de negocio: un pedido corresponde a un único canal.
-- Dos canales diferentes requieren revisión. Repetir el mismo es inocuo.
CREATE VIEW atribucion AS
WITH por_pedido AS (
    SELECT id, COUNT(DISTINCT canal) AS opciones, MIN(canal) AS nombre
    FROM canales
    GROUP BY id
)
SELECT p.id, p.centimos,
       CASE
           WHEN c.id IS NULL THEN 'Sin asignar'
           WHEN c.opciones > 1 THEN 'En conflicto'
           ELSE c.nombre
       END AS canal
FROM confirmados AS p
LEFT JOIN por_pedido AS c ON c.id = p.id;
