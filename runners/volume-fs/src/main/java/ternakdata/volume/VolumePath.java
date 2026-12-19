package ternakdata.volume;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.regex.Pattern;
import org.apache.hadoop.fs.Path;
import org.apache.hadoop.fs.PathIOException;

/**
 * A file or folder of a volume, by its logical path:
 * {@code volume://<catalog>/<namespace>/<volume>/<path>}. In Hadoop's terms the catalog is
 * the authority, and the rest is the path.
 *
 * <p>The rules are the control plane's (control_plane/paths.py, volumes/paths.py), which the
 * volume signer applies again to every key: plain names, and no empty, "." or ".." part,
 * backslash or control character, also once percent-decoded.
 *
 * @param path relative to the volume, without a trailing slash: "" for the volume itself
 */
record VolumePath(String catalog, String namespace, String volume, String path) {

  static final String SCHEME = "volume";
  // Catalog slugs, namespaces and volume names.
  static final Pattern NAME = Pattern.compile("[A-Za-z_][A-Za-z0-9_]*");
  // S3 keys hold at most 1024 bytes; the rest is for `volumes/<uuid>/`.
  static final int MAX_PATH_BYTES = 900;
  private static final Pattern CONTROL = Pattern.compile("[\\x00-\\x1f\\x7f-\\x9f]");
  private static final String FORM = "a path is volume://<catalog>/<namespace>/<volume>/<path>";

  /** The volume path of {@code path}, a path of catalog {@code catalog}'s file system. */
  static VolumePath of(String catalog, Path path) throws PathIOException {
    String full = path.toUri().getPath();
    String rest = full.startsWith("/") ? full.substring(1) : full;
    String[] parts = rest.split("/", 3);
    String logical = "volume://" + catalog + "/" + rest;
    if (parts.length < 2 || !isName(parts[0]) || !isName(parts[1])) {
      throw new PathIOException(logical, "Not in a volume: " + FORM);
    }
    String relative = parts.length == 3 ? stripSlash(parts[2]) : "";
    String problem = relative.isEmpty() ? null : problem(relative);
    if (problem != null) {
      throw new PathIOException(logical, problem);
    }
    return new VolumePath(catalog, parts[0], parts[1], relative);
  }

  static boolean isName(String name) {
    return NAME.matcher(name).matches();
  }

  boolean isRoot() {
    return path.isEmpty();
  }

  /** The last part of the path: the file's or folder's own name. */
  String name() {
    return isRoot() ? volume : path.substring(path.lastIndexOf('/') + 1);
  }

  /** The folder this lies in, or null for the volume itself. */
  VolumePath parent() {
    if (isRoot()) {
      return null;
    }
    int slash = path.lastIndexOf('/');
    return new VolumePath(catalog, namespace, volume, slash < 0 ? "" : path.substring(0, slash));
  }

  /** {@code relative}, a path below this folder. */
  VolumePath child(String relative) {
    return new VolumePath(catalog, namespace, volume, isRoot() ? relative : path + "/" + relative);
  }

  /** Whether {@code other} is this, or lies below it. */
  boolean contains(VolumePath other) {
    return namespace.equals(other.namespace)
        && volume.equals(other.volume)
        && (isRoot() || other.path.equals(path) || other.path.startsWith(path + "/"));
  }

  Path toPath() {
    return new Path(SCHEME, catalog, "/" + namespace + "/" + volume + "/" + path);
  }

  @Override
  public String toString() {
    return "volume://" + catalog + "/" + namespace + "/" + volume + "/" + path;
  }

  private static String stripSlash(String text) {
    return text.endsWith("/") ? text.substring(0, text.length() - 1) : text;
  }

  /** What is wrong with a relative path, or null. As control_plane.paths.check_segments. */
  static String problem(String path) {
    if (path.getBytes(StandardCharsets.UTF_8).length > MAX_PATH_BYTES) {
      return "A path holds at most " + MAX_PATH_BYTES + " bytes";
    }
    // Decoded as far as it goes too: anything that decodes the path later must not find
    // `..` in it either.
    String form = path;
    while (true) {
      if (form.startsWith("/")) {
        return "A path is relative to its volume: no leading '/'";
      }
      if (form.contains("\\")) {
        return "A path separates folders with '/', not '\\'";
      }
      if (CONTROL.matcher(form).find()) {
        return "A path cannot hold control characters";
      }
      for (String segment : form.split("/", -1)) {
        if (segment.isEmpty() || segment.equals(".") || segment.equals("..")) {
          return "A path has an empty, '.' or '..' part; none is allowed";
        }
      }
      String decoded = percentDecoded(form);
      if (decoded.equals(form)) {
        return null;
      }
      form = decoded;
    }
  }

  /** {@code text} with each %XX decoded, as UTF-8; anything else left as it is. */
  static String percentDecoded(String text) {
    if (text.indexOf('%') < 0) {
      return text;
    }
    ByteArrayOutputStream bytes = new ByteArrayOutputStream();
    byte[] raw = text.getBytes(StandardCharsets.UTF_8);
    for (int i = 0; i < raw.length; i++) {
      if (raw[i] == '%' && i + 2 < raw.length) {
        int high = Character.digit(raw[i + 1], 16);
        int low = Character.digit(raw[i + 2], 16);
        if (high >= 0 && low >= 0) {
          bytes.write(high * 16 + low);
          i += 2;
          continue;
        }
      }
      bytes.write(raw[i]);
    }
    return bytes.toString(StandardCharsets.UTF_8);
  }
}
