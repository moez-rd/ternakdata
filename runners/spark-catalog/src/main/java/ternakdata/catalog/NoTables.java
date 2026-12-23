package ternakdata.catalog;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.apache.spark.sql.catalyst.analysis.NoSuchFunctionException;
import org.apache.spark.sql.catalyst.analysis.NoSuchTableException;
import org.apache.spark.sql.connector.catalog.FunctionCatalog;
import org.apache.spark.sql.connector.catalog.Identifier;
import org.apache.spark.sql.connector.catalog.NamespaceChange;
import org.apache.spark.sql.connector.catalog.SupportsNamespaces;
import org.apache.spark.sql.connector.catalog.Table;
import org.apache.spark.sql.connector.catalog.TableCatalog;
import org.apache.spark.sql.connector.catalog.TableChange;
import org.apache.spark.sql.connector.catalog.TableInfo;
import org.apache.spark.sql.connector.catalog.functions.UnboundFunction;
import org.apache.spark.sql.util.CaseInsensitiveStringMap;

/**
 * A Spark catalog that holds no tables and refuses to look one up or make one, saying what to
 * write instead. A run's Spark has it in two places: as {@code spark_catalog}, whose tables
 * would be lost with the run's container, and as the default catalog of a run without one,
 * where Spark looks for every name that starts with none of the run's catalogs.
 */
public final class NoTables implements TableCatalog, SupportsNamespaces, FunctionCatalog {

  static final String SPARK_CATALOG = "spark_catalog";
  // The current namespace until the code picks another: listing tables fails without one.
  private static final String NAMESPACE = "default";

  private String name;

  @Override
  public void initialize(String name, CaseInsensitiveStringMap options) {
    this.name = name;
  }

  @Override
  public String name() {
    return name;
  }

  @Override
  public String[] defaultNamespace() {
    return new String[] {NAMESPACE};
  }

  // Tables

  @Override
  public Identifier[] listTables(String[] namespace) {
    return new Identifier[0];
  }

  @Override
  public Table loadTable(Identifier table) throws NoSuchTableException {
    if (isPath(table)) {
      // SELECT … FROM csv.`volume://…`: Spark reads the path once no table has that name.
      throw new NoSuchTableException(table);
    }
    throw refused(table);
  }

  @Override
  public Table createTable(Identifier table, TableInfo info) {
    throw refused(table);
  }

  @Override
  public Table alterTable(Identifier table, TableChange... changes) {
    throw refused(table);
  }

  @Override
  public boolean dropTable(Identifier table) {
    throw refused(table);
  }

  @Override
  public void renameTable(Identifier from, Identifier to) {
    throw refused(from);
  }

  // Namespaces

  @Override
  public String[][] listNamespaces() {
    return new String[][] {defaultNamespace()};
  }

  @Override
  public String[][] listNamespaces(String[] namespace) {
    return new String[0][];
  }

  @Override
  public Map<String, String> loadNamespaceMetadata(String[] namespace) {
    if (isOwn(namespace)) {
      return Map.of();
    }
    throw refused(namespace);
  }

  @Override
  public void createNamespace(String[] namespace, Map<String, String> metadata) {
    throw refused(namespace);
  }

  @Override
  public void alterNamespace(String[] namespace, NamespaceChange... changes) {
    throw refused(namespace);
  }

  @Override
  public boolean dropNamespace(String[] namespace, boolean cascade) {
    throw refused(namespace);
  }

  // Functions: none, so that Spark says of an unknown one that it is unknown.

  @Override
  public Identifier[] listFunctions(String[] namespace) {
    return new Identifier[0];
  }

  @Override
  public UnboundFunction loadFunction(Identifier function) throws NoSuchFunctionException {
    throw new NoSuchFunctionException(function);
  }

  private RuntimeException refused(Identifier table) {
    List<String> parts = new ArrayList<>();
    if (!isOwn(table.namespace())) {
      parts.addAll(List.of(table.namespace()));
    }
    parts.add(table.name());
    return refused(parts, "catalog", "namespace", "table");
  }

  private RuntimeException refused(String[] namespace) {
    return refused(List.of(namespace), "catalog", "namespace");
  }

  /**
   * Why the name {@code parts} is not here, and how to write it: with the parts of {@code form}.
   * Of the session, not the run: one the code makes itself has none of the run's catalogs.
   */
  private RuntimeException refused(List<String> parts, String... form) {
    String written = String.join(".", parts);
    String whole = String.join(".", form);
    if (SPARK_CATALOG.equals(name)) {
      return new IllegalArgumentException(
          ("Spark's own catalog, spark_catalog, holds no tables: write %s with a catalog of the"
                  + " project, as %s")
              .formatted(written, whole));
    }
    if (parts.size() >= form.length) {
      return new IllegalArgumentException(
          ("This session has no catalog %s: ternakdata.spark has those of the project that were"
                  + " active when the run started")
              .formatted(parts.get(0)));
    }
    return new IllegalArgumentException(
        "This session has no default catalog: write %s with its catalog, as %s"
            .formatted(written, whole));
  }

  private static boolean isOwn(String[] namespace) {
    return namespace.length == 1 && NAMESPACE.equals(namespace[0]);
  }

  private static boolean isPath(Identifier table) {
    return table.namespace().length == 1 && table.name().contains("/");
  }
}
