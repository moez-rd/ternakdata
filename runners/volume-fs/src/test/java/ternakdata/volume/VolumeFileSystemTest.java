package ternakdata.volume;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.OutputStream;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.AccessDeniedException;
import java.util.Arrays;
import java.util.List;
import java.util.Random;
import java.util.function.Consumer;
import org.apache.hadoop.conf.Configuration;
import org.apache.hadoop.fs.FSDataInputStream;
import org.apache.hadoop.fs.FileStatus;
import org.apache.hadoop.fs.FileSystem;
import org.apache.hadoop.fs.Path;
import org.apache.hadoop.fs.PathIOException;
import org.apache.hadoop.fs.PathIsNotEmptyDirectoryException;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

class VolumeFileSystemTest {

  private static final String ROOT = "volume://raw/landing/uploads/";
  private static FakeServer server;

  @BeforeAll
  static void start() throws IOException {
    server = new FakeServer();
  }

  @AfterAll
  static void stop() {
    server.close();
  }

  @BeforeEach
  void empty() {
    server.objects.clear();
    server.requests.clear();
    server.signedWith.clear();
    server.pageSize = 1000;
  }

  private static FileSystem fs(String token) throws IOException {
    return fs(token, conf -> {});
  }

  /** The file system of catalog raw, as a Spark session's settings give it. */
  private static FileSystem fs(String token, Consumer<Configuration> settings)
      throws IOException {
    Configuration conf = new Configuration();
    conf.set(VolumeFileSystem.SIGNER_URI, server.signerUri());
    if (token != null) {
      conf.set("spark.sql.catalog.raw.token", token);
    }
    conf.setBoolean("fs.volume.impl.disable.cache", true);
    settings.accept(conf);
    return FileSystem.get(URI.create("volume://raw/"), conf);
  }

  private static Path path(String relative) {
    return new Path(ROOT + relative);
  }

  private static void write(FileSystem fs, String relative, byte[] bytes) throws IOException {
    try (OutputStream out = fs.create(path(relative), false)) {
      out.write(bytes);
    }
  }

  private static void write(FileSystem fs, String relative, String text) throws IOException {
    write(fs, relative, text.getBytes(StandardCharsets.UTF_8));
  }

  private static String read(FileSystem fs, String relative) throws IOException {
    try (FSDataInputStream in = fs.open(path(relative))) {
      return new String(in.readAllBytes(), StandardCharsets.UTF_8);
    }
  }

  private static List<String> names(FileStatus[] statuses) {
    return Arrays.stream(statuses).map(status -> status.getPath().toString()).sorted().toList();
  }

  /** Nothing outside the volumes' folders was asked for, and no key was shown. */
  private static void assertInVolumes() {
    for (String request : server.requests) {
      String target = request.substring(request.indexOf(' ') + 1);
      boolean inVolume =
          target.startsWith(FakeServer.UPLOADS)
              || target.startsWith(FakeServer.ARCHIVE)
              || target.contains("prefix=" + FakeServer.UPLOADS)
              || target.contains("prefix=" + FakeServer.ARCHIVE)
              || target.contains("delete");
      assertTrue(inVolume, request);
    }
  }

  private static void assertLogical(Exception error, String path) {
    String message = error.getMessage();
    assertTrue(message.contains(path), message);
    assertFalse(message.contains("volumes/"), message);
    assertFalse(message.contains(FakeServer.BUCKET), message);
    assertFalse(message.contains("0198d2a4"), message);
  }

  @Test
  void writesAFileAndReadsItBack() throws IOException {
    FileSystem fs = fs(FakeServer.WRITER);

    write(fs, "2026/orders.csv", "id,amount\n1,10\n");

    assertEquals("id,amount\n1,10\n", server.text(FakeServer.UPLOADS + "2026/orders.csv"));
    assertEquals("id,amount\n1,10\n", read(fs, "2026/orders.csv"));
    FileStatus status = fs.getFileStatus(path("2026/orders.csv"));
    assertTrue(status.isFile());
    assertEquals(15, status.getLen());
    assertTrue(status.getModificationTime() > 0);
    assertEquals(new Path(ROOT + "2026/orders.csv"), status.getPath());
    assertInVolumes();
  }

  @Test
  void listingsShowLogicalPaths() throws IOException {
    server.put(FakeServer.UPLOADS + "a.csv", "a");
    server.put(FakeServer.UPLOADS + "2026/b.csv", "bb");
    server.put(FakeServer.UPLOADS + "2026/03/c.csv", "ccc");
    server.put(FakeServer.UPLOADS + "empty/", "");
    FileSystem fs = fs(FakeServer.READER);

    FileStatus[] top = fs.listStatus(new Path(ROOT));
    FileStatus[] nested = fs.listStatus(path("2026"));

    assertEquals(
        List.of(ROOT + "2026", ROOT + "a.csv", ROOT + "empty"), names(top));
    assertEquals(List.of(ROOT + "2026/03", ROOT + "2026/b.csv"), names(nested));
    assertEquals(0, fs.listStatus(path("empty")).length);
    assertEquals(List.of(ROOT + "a.csv"), names(fs.listStatus(path("a.csv"))));
    assertInVolumes();
  }

  @Test
  void aListingGoesOnPageByPage() throws IOException {
    for (int i = 0; i < 7; i++) {
      server.put(FakeServer.UPLOADS + "part-" + i + ".csv", "x");
      server.put(FakeServer.UPLOADS + "folder-" + i + "/a.csv", "x");
    }
    server.pageSize = 3;

    FileStatus[] all = fs(FakeServer.READER).listStatus(new Path(ROOT));

    assertEquals(14, all.length);
    assertEquals(7, Arrays.stream(all).filter(FileStatus::isDirectory).count());
  }

  @Test
  void foldersExistByWhatIsInThemOrTheirMarker() throws IOException {
    server.put(FakeServer.UPLOADS + "2026/03/c.csv", "c");
    FileSystem fs = fs(FakeServer.WRITER);

    assertTrue(fs.getFileStatus(path("2026")).isDirectory());
    assertTrue(fs.getFileStatus(new Path(ROOT)).isDirectory());
    assertTrue(fs.mkdirs(path("new/folder")));
    assertEquals("", server.text(FakeServer.UPLOADS + "new/folder/"));
    assertTrue(fs.getFileStatus(path("new/folder")).isDirectory());
    assertTrue(fs.mkdirs(path("2026")));
    assertNull(server.text(FakeServer.UPLOADS + "2026/"));
  }

  @Test
  void seeksAndReadsAtAnyPosition() throws IOException {
    byte[] bytes = new byte[600_000];
    new Random(7).nextBytes(bytes);
    server.objects.put(
        FakeServer.UPLOADS + "data.bin", new FakeServer.Stored(bytes, java.time.Instant.now()));
    FileSystem fs = fs(FakeServer.READER);

    try (FSDataInputStream in = fs.open(path("data.bin"))) {
      in.seek(500_000);
      byte[] tail = new byte[100_000];
      in.readFully(tail);
      assertArrayEquals(Arrays.copyOfRange(bytes, 500_000, 600_000), tail);
      assertEquals(-1, in.read());

      byte[] middle = new byte[1000];
      in.readFully(12_345, middle);
      assertArrayEquals(Arrays.copyOfRange(bytes, 12_345, 13_345), middle);

      in.seek(10);
      assertEquals(bytes[10] & 0xff, in.read());
    }
  }

  @Test
  void aLargeFileIsUploadedInParts() throws IOException {
    byte[] bytes = new byte[11 << 20];
    new Random(3).nextBytes(bytes);
    FileSystem fs = fs(FakeServer.WRITER, conf -> conf.set(VolumeFileSystem.PART_SIZE, "5m"));

    write(fs, "big.bin", bytes);

    assertArrayEquals(bytes, server.objects.get(FakeServer.UPLOADS + "big.bin").bytes());
    long parts = server.requests.stream().filter(r -> r.startsWith("PUT ") && r.contains("big.bin")).count();
    assertEquals(3, parts);
  }

  @Test
  void deletesFilesAndFolders() throws IOException {
    server.put(FakeServer.UPLOADS + "2026/a.csv", "a");
    server.put(FakeServer.UPLOADS + "2026/03/b.csv", "b");
    server.put(FakeServer.UPLOADS + "keep/only.csv", "c");
    FileSystem fs = fs(FakeServer.WRITER);

    assertThrows(PathIsNotEmptyDirectoryException.class, () -> fs.delete(path("2026"), false));
    assertTrue(fs.delete(path("2026"), true));
    assertTrue(fs.delete(path("keep/only.csv"), false));
    assertFalse(fs.delete(path("missing.csv"), false));

    assertEquals(List.of(FakeServer.UPLOADS + "keep/"), List.copyOf(server.objects.keySet()));
    // Its last file gone, the folder stays.
    assertTrue(fs.getFileStatus(path("keep")).isDirectory());
    assertInVolumes();
  }

  @Test
  void aVolumeIsNotDeletedHere() throws IOException {
    server.put(FakeServer.UPLOADS + "a.csv", "a");

    assertFalse(fs(FakeServer.WRITER).delete(new Path(ROOT), true));

    assertEquals("a", server.text(FakeServer.UPLOADS + "a.csv"));
  }

  @Test
  void renamesFilesAndFolders() throws IOException {
    server.put(FakeServer.UPLOADS + "_temporary/0/part-0.csv", "p0");
    server.put(FakeServer.UPLOADS + "_temporary/0/sub/part-1.csv", "p1");
    server.put(FakeServer.UPLOADS + "one.csv", "1");
    server.put(FakeServer.UPLOADS + "out/", "");
    FileSystem fs = fs(FakeServer.WRITER);

    assertTrue(fs.rename(path("one.csv"), path("two.csv")));
    assertTrue(fs.rename(path("_temporary/0"), path("final")));
    // Into a folder that exists: under its own name.
    assertTrue(fs.rename(path("two.csv"), path("out")));
    // To another volume of the catalog.
    assertTrue(fs.rename(path("final"), new Path("volume://raw/landing/archive/final")));
    assertFalse(fs.rename(path("missing.csv"), path("x.csv")));

    assertEquals("1", server.text(FakeServer.UPLOADS + "out/two.csv"));
    assertEquals("p0", server.text(FakeServer.ARCHIVE + "final/part-0.csv"));
    assertEquals("p1", server.text(FakeServer.ARCHIVE + "final/sub/part-1.csv"));
    assertNull(server.text(FakeServer.UPLOADS + "one.csv"));
    assertNull(server.text(FakeServer.UPLOADS + "_temporary/0/part-0.csv"));
    assertTrue(fs.getFileStatus(path("_temporary")).isDirectory());
    assertInVolumes();
  }

  @Test
  void aReaderCannotWrite() throws IOException {
    FileSystem fs = fs(FakeServer.READER);

    AccessDeniedException refused =
        assertThrows(AccessDeniedException.class, () -> write(fs, "a.csv", "a"));

    assertLogical(refused, ROOT + "a.csv");
    assertTrue(refused.getMessage().contains("A reader token signs reads only"));
    assertTrue(server.objects.isEmpty());
    assertThrows(AccessDeniedException.class, () -> fs.mkdirs(path("folder")));
  }

  @Test
  void errorsShowLogicalPathsOnly() throws IOException {
    FileSystem fs = fs(FakeServer.READER);

    FileNotFoundException missing =
        assertThrows(FileNotFoundException.class, () -> fs.getFileStatus(path("missing.csv")));
    FileNotFoundException notOpened =
        assertThrows(FileNotFoundException.class, () -> fs.open(path("missing.csv")));
    FileNotFoundException noVolume =
        assertThrows(
            FileNotFoundException.class,
            () -> fs.listStatus(new Path("volume://raw/landing/nothing/")));

    assertLogical(missing, ROOT + "missing.csv");
    assertLogical(notOpened, ROOT + "missing.csv");
    assertLogical(noVolume, "volume://raw/landing/nothing/");
    assertTrue(noVolume.getMessage().contains("has no volume landing.nothing"));
    assertFalse(fs.exists(path("missing.csv")));
  }

  @Test
  void aFileReadAfterItIsDeletedFailsWithItsLogicalPath() throws IOException {
    server.put(FakeServer.UPLOADS + "gone.csv", "soon gone");
    FileSystem fs = fs(FakeServer.READER);

    try (FSDataInputStream in = fs.open(path("gone.csv"))) {
      server.objects.clear();
      IOException failed = assertThrows(IOException.class, in::read);
      assertLogical(failed, ROOT + "gone.csv");
    }
  }

  @Test
  void pathsOutsideAVolumeAreRefused() throws IOException {
    FileSystem fs = fs(FakeServer.READER);

    PathIOException above =
        assertThrows(PathIOException.class, () -> fs.listStatus(new Path("volume://raw/landing")));
    assertThrows(
        PathIOException.class, () -> fs.getFileStatus(path("a/%2e%2e/%2e%2e/%2e%2e/secret")));

    assertTrue(above.getMessage().contains("Not in a volume"), above.getMessage());
    assertTrue(server.requests.isEmpty());
  }

  @Test
  void aSessionReadsOnlyTheCatalogsItHas() throws IOException {
    PathIOException noToken =
        assertThrows(PathIOException.class, () -> fs(null).getFileStatus(path("a.csv")));
    Configuration conf = new Configuration();
    conf.set(VolumeFileSystem.SIGNER_URI, server.signerUri());
    conf.set("spark.sql.catalog.raw.token", FakeServer.READER);
    conf.setBoolean("fs.volume.impl.disable.cache", true);
    FileSystem lab = FileSystem.get(URI.create("volume://lab/"), conf);

    PathIOException otherCatalog =
        assertThrows(
            PathIOException.class,
            () -> lab.getFileStatus(new Path("volume://lab/landing/uploads/a.csv")));

    assertTrue(noToken.getMessage().contains("has no catalog 'raw'"), noToken.getMessage());
    assertTrue(otherCatalog.getMessage().contains("has no catalog 'lab'"));
  }

  @Test
  void aRunTokenIsRenewedBeforeItExpires() throws IOException {
    String token = server.jwt(30);
    FileSystem fs =
        fs(token, conf -> conf.set("spark.sql.catalog.raw.oauth2-server-uri", server.exchangeUri()));

    write(fs, "a.csv", "a");
    write(fs, "b.csv", "b");

    assertEquals(1, server.exchanges.get());
    assertFalse(server.signedWith.contains(token));
  }

  @Test
  void aQuerySessionsTokenIsNeverRenewed() throws IOException {
    String token = server.jwt(30);
    FileSystem fs =
        fs(
            token,
            conf -> {
              conf.set("spark.sql.catalog.raw.oauth2-server-uri", server.exchangeUri());
              conf.setBoolean("spark.sql.catalog.raw.token-refresh-enabled", false);
            });
    int before = server.exchanges.get();

    write(fs, "a.csv", "a");

    assertEquals(before, server.exchanges.get());
    assertTrue(server.signedWith.stream().allMatch(token::equals));
  }

  @Test
  void eachSessionGetsItsOwnFileSystem() throws IOException {
    assertTrue(fs(FakeServer.READER) != fs(FakeServer.WRITER));
  }
}
