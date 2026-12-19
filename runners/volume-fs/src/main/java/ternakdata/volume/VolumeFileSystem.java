package ternakdata.volume;

import java.io.FileNotFoundException;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest.BodyPublishers;
import java.time.Duration;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import org.apache.hadoop.conf.Configuration;
import org.apache.hadoop.fs.BufferedFSInputStream;
import org.apache.hadoop.fs.CreateFlag;
import org.apache.hadoop.fs.FSDataInputStream;
import org.apache.hadoop.fs.FSDataOutputStream;
import org.apache.hadoop.fs.FileAlreadyExistsException;
import org.apache.hadoop.fs.FileStatus;
import org.apache.hadoop.fs.FileSystem;
import org.apache.hadoop.fs.Path;
import org.apache.hadoop.fs.PathIOException;
import org.apache.hadoop.fs.PathIsNotEmptyDirectoryException;
import org.apache.hadoop.fs.permission.FsPermission;
import org.apache.hadoop.util.Progressable;

/**
 * Spark's file system for the files of volumes, by their logical paths:
 * {@code volume://<catalog>/<namespace>/<volume>/<path>}. One file system is one catalog of
 * the Spark session, with that catalog's token from the session's settings.
 *
 * <p>The files are in the catalog's bucket, under {@code volumes/<volume id>/}. The control
 * plane's volume signer says where, and signs each S3 request for them with the control
 * plane's key, after checking the token: Spark holds no storage key, a reader's token signs
 * reads only, and paths, listings and errors show logical paths only.
 *
 * <p>Folders are prefixes, as in the console: one exists while a key lies under it, or its
 * marker ({@code <folder>/}, an empty object) does. A volume itself is always a folder, and
 * cannot be deleted or renamed here.
 *
 * <p>Settings, from the Spark session:
 *
 * <ul>
 *   <li>{@code spark.ternakdata.volume-signer.uri}: the volume signer.
 *   <li>{@code spark.sql.catalog.<catalog>.token}: the catalog's token, as Iceberg has it.
 *   <li>{@code spark.sql.catalog.<catalog>.oauth2-server-uri}: where a run token is renewed,
 *       unless {@code spark.sql.catalog.<catalog>.token-refresh-enabled} is false.
 *   <li>{@code fs.volume.impl.disable.cache}: true, so that a file system, which holds a
 *       session's token, is never given to another session.
 *   <li>{@code fs.volume.multipart.size}: the size of an upload's parts (64 MiB).
 * </ul>
 */
public class VolumeFileSystem extends FileSystem {

  public static final String SIGNER_URI = "spark.ternakdata.volume-signer.uri";
  public static final String PART_SIZE = "fs.volume.multipart.size";
  private static final long DEFAULT_PART_SIZE = 64L << 20;
  // S3 parts are 5 MiB at least, but the last.
  private static final long MIN_PART_SIZE = 5L << 20;
  private static final long BLOCK_SIZE = 32L << 20;
  private static final int PAGE = 1000;
  private static final HttpClient HTTP =
      HttpClient.newBuilder()
          .version(HttpClient.Version.HTTP_1_1)
          .connectTimeout(Duration.ofSeconds(10))
          .build();

  private URI uri;
  private String catalog;
  private Path workingDirectory;
  private String signerUri;
  private String token;
  private URI exchange;
  private long partSize;
  private final Map<String, Volume> volumes = new ConcurrentHashMap<>();

  /** A volume's objects: its storage, and the prefix of its keys ({@code volumes/<id>/}). */
  private record Volume(ObjectStorage storage, String prefix) {

    String fileKey(VolumePath path) {
      return prefix + path.path();
    }

    String folderKey(VolumePath path) {
      return path.isRoot() ? prefix : prefix + path.path() + "/";
    }

    /** The path of a key under this volume, as a listing gives it. */
    VolumePath pathOf(VolumePath root, String key) {
      String relative = key.substring(prefix.length());
      if (relative.endsWith("/")) {
        relative = relative.substring(0, relative.length() - 1);
      }
      return new VolumePath(root.catalog(), root.namespace(), root.volume(), relative);
    }
  }

  @Override
  public String getScheme() {
    return VolumePath.SCHEME;
  }

  @Override
  public void initialize(URI name, Configuration conf) throws IOException {
    super.initialize(name, conf);
    setConf(conf);
    catalog = name.getAuthority();
    if (catalog == null || !VolumePath.isName(catalog)) {
      throw new PathIOException(
          String.valueOf(name),
          "A volume path names its catalog: volume://<catalog>/<namespace>/<volume>/<path>");
    }
    uri = URI.create(VolumePath.SCHEME + "://" + catalog);
    workingDirectory = new Path(uri.toString() + "/");
    signerUri = conf.getTrimmed(SIGNER_URI);
    String prefix = "spark.sql.catalog." + catalog;
    token = conf.getTrimmed(prefix + ".token");
    String exchangeUri = conf.getTrimmed(prefix + ".oauth2-server-uri");
    boolean renew = conf.getBoolean(prefix + ".token-refresh-enabled", true);
    exchange = renew && exchangeUri != null ? URI.create(exchangeUri) : null;
    partSize = Math.max(MIN_PART_SIZE, conf.getLongBytes(PART_SIZE, DEFAULT_PART_SIZE));
  }

  @Override
  public URI getUri() {
    return uri;
  }

  @Override
  public Path getWorkingDirectory() {
    return workingDirectory;
  }

  @Override
  public void setWorkingDirectory(Path directory) {
    workingDirectory = makeQualified(directory);
  }

  @Override
  public long getDefaultBlockSize(Path f) {
    return BLOCK_SIZE;
  }

  @Override
  public String getCanonicalServiceName() {
    // No delegation tokens: the catalog's token is in the session's settings.
    return null;
  }

  @Override
  public FileStatus getFileStatus(Path f) throws IOException {
    VolumePath at = at(f);
    try {
      FileStatus status = statusOf(at, volume(at));
      if (status == null) {
        throw new FileNotFoundException(at + ": No such file or folder");
      }
      return status;
    } catch (IOException e) {
      throw RequestFailed.at(at, e);
    }
  }

  @Override
  public FileStatus[] listStatus(Path f) throws IOException {
    VolumePath at = at(f);
    try {
      Volume volume = volume(at);
      String prefix = volume.folderKey(at);
      List<FileStatus> found = new ArrayList<>();
      boolean marker = false;
      String next = null;
      do {
        ObjectStorage.Listing page = volume.storage().list(prefix, "/", next, PAGE);
        for (ObjectStorage.ObjectInfo object : page.objects()) {
          if (object.key().equals(prefix)) {
            marker = true;
          } else {
            found.add(fileStatus(volume.pathOf(at, object.key()), object));
          }
        }
        for (String folder : page.prefixes()) {
          found.add(folderStatus(volume.pathOf(at, folder)));
        }
        next = page.next();
      } while (next != null);
      if (found.isEmpty() && !marker && !at.isRoot()) {
        ObjectStorage.ObjectInfo file = volume.storage().head(volume.fileKey(at));
        if (file == null) {
          throw new FileNotFoundException(at + ": No such file or folder");
        }
        return new FileStatus[] {fileStatus(at, file)};
      }
      return found.toArray(new FileStatus[0]);
    } catch (IOException e) {
      throw RequestFailed.at(at, e);
    }
  }

  @Override
  public FSDataInputStream open(Path f, int bufferSize) throws IOException {
    VolumePath at = at(f);
    FileStatus status = getFileStatus(f);
    if (status.isDirectory()) {
      throw new FileNotFoundException(at + ": Is a folder, not a file");
    }
    Volume volume = volume(at);
    VolumeInputStream in =
        new VolumeInputStream(
            volume.storage(), volume.fileKey(at), status.getLen(), at, statistics);
    return new FSDataInputStream(new BufferedFSInputStream(in, Math.max(bufferSize, 64 * 1024)));
  }

  @Override
  public FSDataOutputStream create(
      Path f,
      FsPermission permission,
      boolean overwrite,
      int bufferSize,
      short replication,
      long blockSize,
      Progressable progress)
      throws IOException {
    VolumePath at = at(f);
    if (at.isRoot()) {
      throw new FileAlreadyExistsException(at + ": Is a volume, not a file");
    }
    try {
      Volume volume = volume(at);
      FileStatus existing = statusOf(at, volume);
      if (existing != null && existing.isDirectory()) {
        throw new FileAlreadyExistsException(at + ": Is a folder, not a file");
      }
      if (existing != null && !overwrite) {
        throw new FileAlreadyExistsException(at + ": Already exists");
      }
      return new FSDataOutputStream(
          new VolumeOutputStream(volume.storage(), volume.fileKey(at), partSize, at), statistics);
    } catch (IOException e) {
      throw RequestFailed.at(at, e);
    }
  }

  @Override
  public FSDataOutputStream createNonRecursive(
      Path f,
      FsPermission permission,
      EnumSet<CreateFlag> flags,
      int bufferSize,
      short replication,
      long blockSize,
      Progressable progress)
      throws IOException {
    // No folder needs to be made first.
    boolean overwrite = flags.contains(CreateFlag.OVERWRITE);
    return create(f, permission, overwrite, bufferSize, replication, blockSize, progress);
  }

  @Override
  public FSDataOutputStream append(Path f, int bufferSize, Progressable progress)
      throws IOException {
    throw new UnsupportedOperationException(at(f) + ": Files of volumes cannot be appended to");
  }

  @Override
  public boolean mkdirs(Path f, FsPermission permission) throws IOException {
    VolumePath at = at(f);
    try {
      Volume volume = volume(at);
      FileStatus existing = statusOf(at, volume);
      if (existing != null && existing.isFile()) {
        throw new FileAlreadyExistsException(at + ": Is a file, not a folder");
      }
      if (existing == null) {
        volume.storage().put(volume.folderKey(at), BodyPublishers.noBody());
      }
      return true;
    } catch (IOException e) {
      throw RequestFailed.at(at, e);
    }
  }

  @Override
  public boolean delete(Path f, boolean recursive) throws IOException {
    VolumePath at = at(f);
    if (at.isRoot()) {
      // A volume is deleted in the console or the API, not by Spark.
      return false;
    }
    try {
      Volume volume = volume(at);
      FileStatus status = statusOf(at, volume);
      if (status == null) {
        return false;
      }
      if (status.isFile()) {
        volume.storage().delete(volume.fileKey(at));
      } else {
        List<String> keys = keysUnder(volume, volume.folderKey(at));
        if (!recursive && keys.stream().anyMatch(key -> !key.equals(volume.folderKey(at)))) {
          throw new PathIsNotEmptyDirectoryException(at.toString());
        }
        deleteAll(volume, keys);
      }
      keepFolder(volume, at.parent());
      return true;
    } catch (IOException e) {
      throw RequestFailed.at(at, e);
    }
  }

  @Override
  public boolean rename(Path src, Path dst) throws IOException {
    VolumePath from = at(src);
    VolumePath to = at(dst);
    if (from.isRoot()) {
      return false;
    }
    try {
      Volume source = volume(from);
      FileStatus status = statusOf(from, source);
      if (status == null) {
        return false;
      }
      Volume target = volume(to);
      FileStatus existing = statusOf(to, target);
      if (existing != null && existing.isDirectory()) {
        to = to.child(from.name());
        existing = statusOf(to, target);
      }
      if (existing != null) {
        return from.equals(to);
      }
      if (status.isDirectory() && from.contains(to)) {
        return false;
      }
      if (status.isFile()) {
        source.storage().copy(source.fileKey(from), target.fileKey(to));
        source.storage().delete(source.fileKey(from));
      } else {
        String fromKey = source.folderKey(from);
        String toKey = target.folderKey(to);
        List<String> keys = keysUnder(source, fromKey);
        for (String key : keys) {
          source.storage().copy(key, toKey + key.substring(fromKey.length()));
        }
        deleteAll(source, keys);
      }
      keepFolder(source, from.parent());
      return true;
    } catch (IOException e) {
      throw RequestFailed.at(from, e);
    }
  }

  /** The path in this catalog that {@code f} names, checked. */
  private VolumePath at(Path f) throws IOException {
    return VolumePath.of(catalog, makeQualified(f));
  }

  /** The volume that {@code at} lies in: where its files are, as the volume signer says. */
  private Volume volume(VolumePath at) throws IOException {
    String name = at.namespace() + "/" + at.volume();
    Volume known = volumes.get(name);
    if (known != null) {
      return known;
    }
    VolumeSigner signer = signer(at);
    CatalogToken catalogToken = CatalogToken.of(HTTP, token, exchange);
    VolumeSigner.Location location =
        signer.locate(catalogToken.value(), catalog, at.namespace(), at.volume());
    ObjectStorage storage =
        new ObjectStorage(
            HTTP, signer, catalogToken, location.endpoint(), location.bucket(), location.region());
    Volume volume = new Volume(storage, location.prefix());
    volumes.put(name, volume);
    return volume;
  }

  private VolumeSigner signer(VolumePath at) throws IOException {
    if (signerUri == null) {
      throw new PathIOException(
          at.toString(), "This Spark session reads no volumes: it has no " + SIGNER_URI);
    }
    if (token == null) {
      throw new PathIOException(
          at.toString(), "This Spark session has no catalog '" + catalog + "'");
    }
    return new VolumeSigner(HTTP, signerUri);
  }

  /** The status of a file or folder, or null if there is neither. */
  private FileStatus statusOf(VolumePath at, Volume volume) throws IOException {
    if (at.isRoot()) {
      return folderStatus(at);
    }
    ObjectStorage.ObjectInfo file = volume.storage().head(volume.fileKey(at));
    if (file != null) {
      return fileStatus(at, file);
    }
    ObjectStorage.Listing any = volume.storage().list(volume.folderKey(at), null, null, 1);
    return any.objects().isEmpty() && any.prefixes().isEmpty() ? null : folderStatus(at);
  }

  private List<String> keysUnder(Volume volume, String prefix) throws IOException {
    List<String> keys = new ArrayList<>();
    String next = null;
    do {
      ObjectStorage.Listing page = volume.storage().list(prefix, null, next, PAGE);
      page.objects().forEach(object -> keys.add(object.key()));
      next = page.next();
    } while (next != null);
    return keys;
  }

  private void deleteAll(Volume volume, List<String> keys) throws IOException {
    for (int from = 0; from < keys.size(); from += ObjectStorage.MAX_DELETE) {
      List<String> batch = keys.subList(from, Math.min(keys.size(), from + ObjectStorage.MAX_DELETE));
      volume.storage().delete(batch);
    }
  }

  /** Keeps {@code folder} when its last file has gone, with a marker. */
  private void keepFolder(Volume volume, VolumePath folder) throws IOException {
    if (folder == null || folder.isRoot()) {
      return;
    }
    String key = volume.folderKey(folder);
    ObjectStorage.Listing any = volume.storage().list(key, null, null, 1);
    if (any.objects().isEmpty() && any.prefixes().isEmpty()) {
      volume.storage().put(key, BodyPublishers.noBody());
    }
  }

  private static FileStatus fileStatus(VolumePath at, ObjectStorage.ObjectInfo object) {
    return new FileStatus(object.size(), false, 1, BLOCK_SIZE, object.modified(), at.toPath());
  }

  private static FileStatus folderStatus(VolumePath at) {
    return new FileStatus(0, true, 1, BLOCK_SIZE, 0, at.toPath());
  }
}
