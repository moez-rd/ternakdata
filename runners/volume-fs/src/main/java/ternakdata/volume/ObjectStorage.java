package ternakdata.volume;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InterruptedIOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpRequest.BodyPublisher;
import java.net.http.HttpRequest.BodyPublishers;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.time.Instant;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import javax.xml.XMLConstants;
import javax.xml.parsers.DocumentBuilderFactory;
import javax.xml.parsers.ParserConfigurationException;
import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.Node;
import org.w3c.dom.NodeList;
import org.xml.sax.SAXException;

/**
 * The S3 requests for one catalog's bucket, path-style, each signed first by the volume
 * signer with the catalog's token: the file system holds no storage key. Keys are given in
 * full ({@code volumes/<id>/…}); messages never hold them.
 */
final class ObjectStorage {

  /** An object: its key, size in bytes and last change (epoch milliseconds). */
  record ObjectInfo(String key, long size, long modified) {}

  /** A page of a listing; {@code next} continues it, or is null on the last page. */
  record Listing(List<ObjectInfo> objects, List<String> prefixes, String next) {}

  // DeleteObjects takes at most this many keys.
  static final int MAX_DELETE = 1000;
  private static final Duration TIMEOUT = Duration.ofSeconds(60);
  private static final int ATTEMPTS = 3;
  // Set by the HTTP client itself: never sent as signed.
  private static final Set<String> RESTRICTED =
      Set.of("host", "content-length", "connection", "expect", "upgrade");
  private static final HexFormat HEX = HexFormat.of();

  private final HttpClient http;
  private final VolumeSigner signer;
  private final CatalogToken token;
  private final String endpoint;
  private final String bucket;
  private final String region;

  ObjectStorage(
      HttpClient http,
      VolumeSigner signer,
      CatalogToken token,
      String endpoint,
      String bucket,
      String region) {
    this.http = http;
    this.signer = signer;
    this.token = token;
    this.endpoint = endpoint.endsWith("/") ? endpoint.substring(0, endpoint.length() - 1) : endpoint;
    this.bucket = bucket;
    this.region = region;
  }

  /** The object at {@code key}, or null if there is none. */
  ObjectInfo head(String key) throws IOException {
    HttpResponse<InputStream> response = send("HEAD", key, "", Map.of(), Map.of(), null, null);
    if (response.statusCode() == 404) {
      close(response.body());
      return null;
    }
    close(check(response, 200));
    long size = response.headers().firstValueAsLong("Content-Length").orElse(0);
    long modified =
        response.headers().firstValue("Last-Modified").map(ObjectStorage::httpDate).orElse(0L);
    return new ObjectInfo(key, size, modified);
  }

  /**
   * The object's bytes from {@code from} on, or null when {@code from} is past its end. The
   * caller closes the stream.
   */
  InputStream get(String key, long from) throws IOException {
    Map<String, String> range = from > 0 ? Map.of("Range", "bytes=" + from + "-") : Map.of();
    HttpResponse<InputStream> response = send("GET", key, "", Map.of(), range, null, null);
    if (response.statusCode() == 416) {
      response.body().close();
      return null;
    }
    check(response, 200, 206);
    return response.body();
  }

  /** One page of the keys under {@code prefix}, folded at {@code delimiter} if not null. */
  Listing list(String prefix, String delimiter, String continuation, int max) throws IOException {
    StringBuilder query = new StringBuilder("list-type=2&prefix=").append(encode(prefix, false));
    if (delimiter != null) {
      query.append("&delimiter=").append(encode(delimiter, false));
    }
    if (continuation != null) {
      query.append("&continuation-token=").append(encode(continuation, false));
    }
    query.append("&max-keys=").append(max);
    HttpResponse<InputStream> response =
        send("GET", null, query.toString(), Map.of(), Map.of(), null, null);
    Element root = xml(check(response, 200));
    List<ObjectInfo> objects = new ArrayList<>();
    for (Element content : children(root, "Contents")) {
      objects.add(
          new ObjectInfo(
              text(content, "Key"),
              Long.parseLong(text(content, "Size")),
              Instant.parse(text(content, "LastModified")).toEpochMilli()));
    }
    List<String> prefixes = new ArrayList<>();
    for (Element common : children(root, "CommonPrefixes")) {
      prefixes.add(text(common, "Prefix"));
    }
    String next = "true".equals(text(root, "IsTruncated")) ? text(root, "NextContinuationToken") : null;
    return new Listing(objects, prefixes, next == null || next.isEmpty() ? null : next);
  }

  void put(String key, BodyPublisher body) throws IOException {
    close(check(send("PUT", key, "", Map.of(), Map.of(), body, null), 200));
  }

  void copy(String from, String to) throws IOException {
    Map<String, String> source = Map.of("x-amz-copy-source", bucket + "/" + encode(from, true));
    InputStream answer = check(send("PUT", to, "", source, Map.of(), null, null), 200);
    // S3 may answer 200 to a copy that failed, with the error in the body.
    Element root = xml(answer);
    if ("Error".equals(root.getLocalName())) {
      throw new RequestFailed(500, "The object storage could not copy (" + text(root, "Code") + ")");
    }
  }

  void delete(String key) throws IOException {
    close(check(send("DELETE", key, "", Map.of(), Map.of(), null, null), 200, 204));
  }

  /** Deletes up to {@link #MAX_DELETE} keys at once. */
  void delete(List<String> keys) throws IOException {
    StringBuilder xml = new StringBuilder("<Delete>");
    for (String key : keys) {
      xml.append("<Object><Key>").append(escape(key)).append("</Key></Object>");
    }
    String body = xml.append("<Quiet>true</Quiet></Delete>").toString();
    byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
    Map<String, String> headers = new LinkedHashMap<>();
    headers.put("Content-MD5", Base64.getEncoder().encodeToString(digest("MD5", bytes)));
    headers.put("x-amz-content-sha256", HEX.formatHex(digest("SHA-256", bytes)));
    headers.put("Content-Type", "application/xml");
    HttpResponse<InputStream> response =
        send("POST", null, "delete=", headers, Map.of(), BodyPublishers.ofByteArray(bytes), body);
    Element root = xml(check(response, 200));
    if (!children(root, "Error").isEmpty()) {
      throw new RequestFailed(500, "The object storage could not delete some files");
    }
  }

  /** Starts a multipart upload; returns its id. */
  String startUpload(String key) throws IOException {
    Element root = xml(check(send("POST", key, "uploads=", Map.of(), Map.of(), null, null), 200));
    return text(root, "UploadId");
  }

  /** Uploads one part from a file; returns its ETag. */
  String uploadPart(String key, String upload, int number, Path file) throws IOException {
    String query = "partNumber=" + number + "&uploadId=" + encode(upload, false);
    HttpResponse<InputStream> response =
        send("PUT", key, query, Map.of(), Map.of(), BodyPublishers.ofFile(file), null);
    close(check(response, 200));
    return response
        .headers()
        .firstValue("ETag")
        .orElseThrow(() -> new RequestFailed(500, "The object storage gave a part no ETag"));
  }

  void completeUpload(String key, String upload, List<String> etags) throws IOException {
    StringBuilder xml = new StringBuilder("<CompleteMultipartUpload>");
    for (int i = 0; i < etags.size(); i++) {
      xml.append("<Part><PartNumber>")
          .append(i + 1)
          .append("</PartNumber><ETag>")
          .append(escape(etags.get(i)))
          .append("</ETag></Part>");
    }
    xml.append("</CompleteMultipartUpload>");
    BodyPublisher body = BodyPublishers.ofString(xml.toString());
    String query = "uploadId=" + encode(upload, false);
    Element root = xml(check(send("POST", key, query, Map.of(), Map.of(), body, null), 200));
    if ("Error".equals(root.getLocalName())) {
      throw new RequestFailed(500, "The object storage could not complete an upload");
    }
  }

  void abortUpload(String key, String upload) throws IOException {
    String query = "uploadId=" + encode(upload, false);
    close(check(send("DELETE", key, query, Map.of(), Map.of(), null, null), 200, 204));
  }

  /**
   * Sends one request, signed by the volume signer, again on a lost connection or a busy
   * storage. {@code signed} headers are signed with it; {@code unsigned} ones are only sent.
   */
  private HttpResponse<InputStream> send(
      String method,
      String key,
      String query,
      Map<String, String> signed,
      Map<String, String> unsigned,
      BodyPublisher body,
      String signerBody)
      throws IOException {
    String path = "/" + bucket + (key == null ? "" : "/" + encode(key, true));
    URI uri = URI.create(endpoint + path + (query.isEmpty() ? "" : "?" + query));
    Map<String, List<String>> toSign = new LinkedHashMap<>();
    signed.forEach((name, value) -> toSign.put(name, List.of(value)));
    // Starting an upload twice would leave one behind: sent once only.
    int attempts = "POST".equals(method) && "uploads=".equals(query) ? 1 : ATTEMPTS;
    for (int attempt = 1; ; attempt++) {
      VolumeSigner.Signed signature =
          signer.sign(token.value(), method, uri, region, toSign, signerBody);
      HttpRequest.Builder request =
          HttpRequest.newBuilder(signature.uri())
              .timeout(TIMEOUT)
              .method(method, body == null ? BodyPublishers.noBody() : body);
      signature
          .headers()
          .forEach(
              (name, values) -> {
                if (!RESTRICTED.contains(name.toLowerCase())) {
                  values.forEach(value -> request.header(name, value));
                }
              });
      unsigned.forEach(request::header);
      try {
        HttpResponse<InputStream> response =
            http.send(request.build(), HttpResponse.BodyHandlers.ofInputStream());
        if (response.statusCode() < 500 || attempt == attempts) {
          return response;
        }
        close(response.body());
      } catch (InterruptedException e) {
        Thread.currentThread().interrupt();
        throw new InterruptedIOException("A request to the object storage was interrupted");
      } catch (IOException e) {
        if (attempt == attempts) {
          throw new RequestFailed(
              0, "Could not reach the object storage (" + e.getClass().getSimpleName() + ")");
        }
      }
      pause(attempt);
    }
  }

  /** The body of {@code response} if its status is one of {@code expected}; else the error. */
  private static InputStream check(HttpResponse<InputStream> response, int... expected)
      throws IOException {
    for (int status : expected) {
      if (response.statusCode() == status) {
        return response.body();
      }
    }
    String code;
    try (InputStream body = response.body()) {
      byte[] bytes = body.readAllBytes();
      code = bytes.length == 0 ? "" : text(xml(new ByteArrayInputStream(bytes)), "Code");
    } catch (IOException e) {
      code = "";
    }
    int status = response.statusCode();
    String reason =
        switch (status) {
          case 404 -> "No such file or folder";
          case 403 -> "The object storage refused the request";
          default -> "The object storage answered HTTP " + status;
        };
    throw new RequestFailed(status, code == null || code.isEmpty() ? reason : reason + " (" + code + ")");
  }

  /** {@code text} percent-encoded as S3 signs it: all but unreserved characters (and '/'). */
  static String encode(String text, boolean keepSlash) {
    StringBuilder encoded = new StringBuilder();
    for (byte b : text.getBytes(StandardCharsets.UTF_8)) {
      char c = (char) (b & 0xff);
      if ((c >= 'A' && c <= 'Z')
          || (c >= 'a' && c <= 'z')
          || (c >= '0' && c <= '9')
          || c == '-'
          || c == '_'
          || c == '.'
          || c == '~'
          || (keepSlash && c == '/')) {
        encoded.append(c);
      } else {
        encoded.append('%').append(HEX.toHexDigits(b).toUpperCase());
      }
    }
    return encoded.toString();
  }

  private static Element xml(InputStream body) throws IOException {
    try (InputStream in = body) {
      DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
      factory.setNamespaceAware(true);
      factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
      factory.setFeature(XMLConstants.FEATURE_SECURE_PROCESSING, true);
      factory.setExpandEntityReferences(false);
      Document document = factory.newDocumentBuilder().parse(in);
      return document.getDocumentElement();
    } catch (IOException e) {
      throw RequestFailed.lost(e);
    } catch (ParserConfigurationException | SAXException e) {
      throw new RequestFailed(500, "The object storage answered with XML that cannot be read");
    }
  }

  private static List<Element> children(Element parent, String name) {
    List<Element> found = new ArrayList<>();
    NodeList nodes = parent.getChildNodes();
    for (int i = 0; i < nodes.getLength(); i++) {
      Node node = nodes.item(i);
      if (node instanceof Element element && name.equals(element.getLocalName())) {
        found.add(element);
      }
    }
    return found;
  }

  private static String text(Element parent, String name) {
    List<Element> found = children(parent, name);
    return found.isEmpty() ? null : found.get(0).getTextContent();
  }

  private static String escape(String text) {
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;");
  }

  private static long httpDate(String value) {
    try {
      return ZonedDateTime.parse(value, DateTimeFormatter.RFC_1123_DATE_TIME).toInstant().toEpochMilli();
    } catch (RuntimeException e) {
      return 0L;
    }
  }

  private static byte[] digest(String algorithm, byte[] bytes) {
    try {
      return MessageDigest.getInstance(algorithm).digest(bytes);
    } catch (NoSuchAlgorithmException e) {
      throw new IllegalStateException(e);
    }
  }

  private static void close(InputStream body) throws IOException {
    try (InputStream in = body) {
      // Read to the end, so the connection can be used again.
      in.transferTo(java.io.OutputStream.nullOutputStream());
    } catch (IOException e) {
      throw RequestFailed.lost(e);
    }
  }

  private static void pause(int attempt) throws InterruptedIOException {
    try {
      Thread.sleep(200L << attempt);
    } catch (InterruptedException e) {
      Thread.currentThread().interrupt();
      throw new InterruptedIOException("A request to the object storage was interrupted");
    }
  }
}
