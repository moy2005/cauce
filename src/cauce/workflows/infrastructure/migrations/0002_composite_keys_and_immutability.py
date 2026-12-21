"""Lo que el ORM no expresa: llaves foráneas compuestas y versiones publicadas inmutables.

- Cada arista apunta a sus dos nodos por (versión, clave). Renombrar un paso del borrador
  arrastra sus aristas (ON UPDATE CASCADE).
- Una versión publicada no admite UPDATE, ni altas o cambios en sus nodos y aristas
  (ADR 0004). Borrar sí se permite: es lo que hace borrar el flujo o el espacio entero.
"""

from django.db import migrations

FORWARD = """
ALTER TABLE workflow_edge
  ADD CONSTRAINT edge_source_node_fk FOREIGN KEY (version_id, source_key)
    REFERENCES workflow_node (version_id, key) ON UPDATE CASCADE ON DELETE CASCADE
    DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT edge_target_node_fk FOREIGN KEY (version_id, target_key)
    REFERENCES workflow_node (version_id, key) ON UPDATE CASCADE ON DELETE CASCADE
    DEFERRABLE INITIALLY DEFERRED;

CREATE FUNCTION workflow_version_immutable() RETURNS trigger AS $$
BEGIN
  IF OLD.published_at IS NOT NULL THEN
    RAISE EXCEPTION 'workflow_version % está publicada y no se puede modificar', OLD.id
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER workflow_version_no_update BEFORE UPDATE ON workflow_version
  FOR EACH ROW EXECUTE FUNCTION workflow_version_immutable();

CREATE FUNCTION workflow_definition_immutable() RETURNS trigger AS $$
BEGIN
  IF (TG_OP = 'UPDATE' AND EXISTS (
        SELECT 1 FROM workflow_version WHERE id = OLD.version_id AND published_at IS NOT NULL))
     OR EXISTS (
        SELECT 1 FROM workflow_version WHERE id = NEW.version_id AND published_at IS NOT NULL)
  THEN
    RAISE EXCEPTION '% de una versión publicada no se puede modificar', TG_TABLE_NAME
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER workflow_node_frozen BEFORE INSERT OR UPDATE ON workflow_node
  FOR EACH ROW EXECUTE FUNCTION workflow_definition_immutable();
CREATE TRIGGER workflow_edge_frozen BEFORE INSERT OR UPDATE ON workflow_edge
  FOR EACH ROW EXECUTE FUNCTION workflow_definition_immutable();
"""

BACKWARD = """
DROP TRIGGER workflow_edge_frozen ON workflow_edge;
DROP TRIGGER workflow_node_frozen ON workflow_node;
DROP FUNCTION workflow_definition_immutable();
DROP TRIGGER workflow_version_no_update ON workflow_version;
DROP FUNCTION workflow_version_immutable();
ALTER TABLE workflow_edge DROP CONSTRAINT edge_target_node_fk,
  DROP CONSTRAINT edge_source_node_fk;
"""


class Migration(migrations.Migration):
    dependencies = [("workflows", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
