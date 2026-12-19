package ternakdata.volume;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.apache.hadoop.fs.Path;
import org.apache.hadoop.fs.PathIOException;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.junit.jupiter.api.Test;

class VolumePathTest {

  private static VolumePath parse(String path) throws PathIOException {
    return VolumePath.of("raw", new Path(path));
  }

  @Test
  void aPathHasItsVolumeAndARelativePath() throws PathIOException {
    VolumePath file = parse("volume://raw/landing/uploads/2026/orders.csv");

    assertEquals(new VolumePath("raw", "landing", "uploads", "2026/orders.csv"), file);
    assertEquals("volume://raw/landing/uploads/2026/orders.csv", file.toString());
    assertEquals(new Path("volume://raw/landing/uploads/2026/orders.csv"), file.toPath());
    assertEquals("orders.csv", file.name());
    assertEquals(parse("volume://raw/landing/uploads/2026"), file.parent());
  }

  @Test
  void theVolumeItselfIsItsRoot() throws PathIOException {
    VolumePath root = parse("volume://raw/landing/uploads/");

    assertTrue(root.isRoot());
    assertEquals("volume://raw/landing/uploads/", root.toString());
    assertNull(root.parent());
    assertEquals(root, parse("volume://raw/landing/uploads"));
    assertEquals(parse("volume://raw/landing/uploads/a"), root.child("a"));
  }

  @Test
  void aFolderContainsWhatLiesBelowIt() throws PathIOException {
    VolumePath folder = parse("volume://raw/landing/uploads/2026");

    assertTrue(folder.contains(parse("volume://raw/landing/uploads/2026/a.csv")));
    assertTrue(folder.contains(folder));
    assertFalse(folder.contains(parse("volume://raw/landing/uploads/2026-old/a.csv")));
    assertFalse(folder.contains(parse("volume://raw/landing/archive/2026/a.csv")));
  }

  @Test
  void namesAndPathsWithSpacesKeepThem() throws PathIOException {
    VolumePath file = parse("volume://raw/landing/uploads/a file (1).csv");

    assertEquals("a file (1).csv", file.path());
    assertEquals("volume://raw/landing/uploads/a file (1).csv", file.toPath().toString());
  }

  @ParameterizedTest
  @ValueSource(
      strings = {
        "volume://raw/",
        "volume://raw/landing",
        "volume://raw/landing-zone/uploads/a.csv",
        "volume://raw/1landing/uploads/a.csv",
      })
  void aPathOutsideAVolumeIsRefused(String path) {
    PathIOException refused = assertThrows(PathIOException.class, () -> parse(path));

    assertTrue(refused.getMessage().contains("Not in a volume"), refused.getMessage());
  }

  @ParameterizedTest
  @ValueSource(
      strings = {
        "volume://raw/landing/uploads/%2e%2e/secret",
        "volume://raw/landing/uploads/a/%252e%252e/b",
        "volume://raw/landing/uploads/a%5cb",
        "volume://raw/landing/uploads/a%00b",
        "volume://raw/landing/uploads/a%2F%2Fb",
      })
  void aPathThatCouldLeaveItsVolumeIsRefused(String path) {
    assertThrows(PathIOException.class, () -> parse(path));
  }

  @Test
  void aPathHoldsAtMost900Bytes() {
    String name = "é".repeat(451);

    PathIOException refused =
        assertThrows(PathIOException.class, () -> parse("volume://raw/landing/uploads/" + name));

    assertTrue(refused.getMessage().contains("at most 900 bytes"), refused.getMessage());
  }

  @Test
  void percentDecodingLeavesWhatIsNotAnEscape() {
    assertEquals("a b%zz%", VolumePath.percentDecoded("a%20b%zz%"));
    assertEquals("é", VolumePath.percentDecoded("%C3%A9"));
  }
}
