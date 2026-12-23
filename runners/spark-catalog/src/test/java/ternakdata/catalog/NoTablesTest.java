package ternakdata.catalog;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.Map;
import org.apache.spark.sql.catalyst.analysis.NoSuchFunctionException;
import org.apache.spark.sql.catalyst.analysis.NoSuchTableException;
import org.apache.spark.sql.connector.catalog.Identifier;
import org.apache.spark.sql.util.CaseInsensitiveStringMap;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.function.Executable;

class NoTablesTest {

  private static final String WITH_CATALOG = " with its catalog, as catalog.namespace";
  private static final String LACKS_PRD =
      "This session has no catalog prd: ternakdata.spark has those of the project that were active"
          + " when the run started";

  private final NoTables none = named("no-default");

  private static NoTables named(String name) {
    NoTables catalog = new NoTables();
    catalog.initialize(name, CaseInsensitiveStringMap.empty());
    return catalog;
  }

  private static Identifier table(String name, String... namespace) {
    return Identifier.of(namespace, name);
  }

  private static String refusal(Executable action) {
    return assertThrows(IllegalArgumentException.class, action).getMessage();
  }

  @Test
  void aTableNamedAloneIsToldToNameItsCatalog() {
    String expected = "This session has no default catalog: write orders" + WITH_CATALOG + ".table";

    // Spark puts the current namespace before a name that has none.
    Identifier orders = table("orders", "default");
    assertEquals(expected, refusal(() -> none.loadTable(orders)));
    assertEquals(expected, refusal(() -> none.tableExists(orders)));
    assertEquals(expected, refusal(() -> none.createTable(orders, null)));
    assertEquals(expected, refusal(() -> none.alterTable(orders)));
    assertEquals(expected, refusal(() -> none.dropTable(orders)));
    assertEquals(expected, refusal(() -> none.renameTable(orders, table("old"))));
  }

  @Test
  void aTableNamedWithItsNamespaceKeepsItInTheMessage() {
    assertEquals(
        "This session has no default catalog: write sales.orders" + WITH_CATALOG + ".table",
        refusal(() -> none.loadTable(table("orders", "sales"))));
  }

  @Test
  void aCatalogTheRunLacksIsNamed() {
    assertEquals(LACKS_PRD, refusal(() -> none.loadTable(table("orders", "prd", "sales"))));
    String[] sales = {"prd", "sales"};
    assertEquals(LACKS_PRD, refusal(() -> none.createNamespace(sales, Map.of())));
  }

  @Test
  void sparksOwnCatalogHoldsNoTables() {
    NoTables own = named(NoTables.SPARK_CATALOG);

    assertEquals(
        "Spark's own catalog, spark_catalog, holds no tables: write orders with a catalog of the"
            + " project, as catalog.namespace.table",
        refusal(() -> own.createTable(table("orders", "default"), null)));
  }

  @Test
  void aNamespaceIsRefusedToo() {
    String expected = "This session has no default catalog: write sales" + WITH_CATALOG;
    String[] sales = {"sales"};

    assertEquals(expected, refusal(() -> none.createNamespace(sales, Map.of())));
    assertEquals(expected, refusal(() -> none.namespaceExists(sales)));
    assertEquals(expected, refusal(() -> none.dropNamespace(sales, false)));
  }

  @Test
  void listingItFindsNothing() throws Exception {
    assertArrayEquals(new String[] {"default"}, none.defaultNamespace());
    assertTrue(none.namespaceExists(none.defaultNamespace()));
    assertArrayEquals(new String[][] {{"default"}}, none.listNamespaces());
    assertEquals(0, none.listTables(none.defaultNamespace()).length);
    assertEquals(0, none.listFunctions(none.defaultNamespace()).length);
    assertFalse(none.functionExists(table("nope", "default")));
  }

  @Test
  void sparkReadsPathsAndSaysOfAnUnknownFunctionThatItIsUnknown() {
    Identifier path = table("volume://raw/shop/landing/orders.csv", "csv");

    assertThrows(NoSuchTableException.class, () -> none.loadTable(path));
    assertThrows(NoSuchFunctionException.class, () -> none.loadFunction(table("nope", "default")));
  }
}
