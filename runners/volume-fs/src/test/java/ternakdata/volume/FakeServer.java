package ternakdata.volume;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.NavigableMap;
import java.util.TreeMap;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentSkipListMap;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * The control plane's volume signer and token exchange, and an S3 object storage, in one
 * HTTP server, as far as the file system uses them. Catalog "raw" has volumes
 * landing.uploads and landing.archive; tokens are a writer's, a reader's, or JWTs made
 * with {@link #jwt}, a writer's.
 */
final class FakeServer implements AutoCloseable {

  static final String BUCKET = "ternakdata-0198d2a4-5b6c-7d8e-9f01-23456789abcd";
  static final String UPLOADS = "volumes/0198d2a4-0000-7000-8000-000000000001/";
  static final String ARCHIVE = "volumes/0198d2a4-0000-7000-8000-000000000002/";
  static final String WRITER = "writer-token";
  static final String READER = "reader-token";

  private static final ObjectMapper JSON = new ObjectMapper();
  private static final Map<String, String> VOLUMES =
      Map.of("landing/uploads", UPLOADS, "landing/archive", ARCHIVE);
  private static final Pattern KEY = Pattern.compile("<Key>([^<]*)</Key>");

  /** An object: its bytes and when it was written. */
  record Stored(byte[] bytes, Instant modified) {}

  final NavigableMap<String, Stored> objects = new ConcurrentSkipListMap<>();
  // Every S3 request: "METHOD key-or-query".
  final List<String> requests = new CopyOnWriteArrayList<>();
  // The tokens the signer was asked with.
  final List<String> signedWith = new CopyOnWriteArrayList<>();
  final AtomicInteger exchanges = new AtomicInteger();
  // At most this many entries in a page of a listing.
  volatile int pageSize = 1000;

  private final Map<String, Boolean> writers = new ConcurrentHashMap<>();
  private final Map<String, Map<Integer, byte[]>> uploads = new ConcurrentHashMap<>();
  private final AtomicInteger uploadIds = new AtomicInteger();
  private final AtomicInteger tokenIds = new AtomicInteger();
  private final HttpServer server;

  FakeServer() throws IOException {
    writers.put(WRITER, true);
    writers.put(READER, false);
    server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
    server.setExecutor(Executors.newCachedThreadPool());
    server.createContext("/volume-signer/", this::signer);
    server.createContext("/token", this::exchange);
    server.createContext("/" + BUCKET, this::storage);
    server.start();
  }

  String base() {
    return "http://127.0.0.1:" + server.getAddress().getPort();
  }

  String signerUri() {
    return base() + "/volume-signer";
  }

  String exchangeUri() {
    return base() + "/token";
  }

  /** A writer's token that expires in {@code seconds}. */
  String jwt(long seconds) {
    String header = encode("{\"alg\":\"none\"}");
    long exp = Instant.now().getEpochSecond() + seconds;
    int id = tokenIds.incrementAndGet();
    String claims = "{\"exp\":" + exp + ",\"jti\":" + id + "}";
    String token = header + "." + encode(claims) + "." + encode("signature-" + id);
    writers.put(token, true);
    return token;
  }

  void put(String key, String text) {
    objects.put(key, new Stored(text.getBytes(StandardCharsets.UTF_8), Instant.now()));
  }

  String text(String key) {
    Stored stored = objects.get(key);
    return stored == null ? null : new String(stored.bytes(), StandardCharsets.UTF_8);
  }

  @Override
  public void close() {
    server.stop(0);
  }

  // The volume signer.

  private void signer(HttpExchange exchange) throws IOException {
    String token = bearer(exchange);
    Boolean writer = token == null ? null : writers.get(token);
    if (writer == null) {
      error(exchange, 401, "The token is not valid or has expired");
      return;
    }
    String path = exchange.getRequestURI().getPath();
    if (path.startsWith("/volume-signer/v1/volumes/")) {
      String[] name = path.substring("/volume-signer/v1/volumes/".length()).split("/");
      if (!name[0].equals("raw")) {
        error(exchange, 403, "The token is not one of catalog '" + name[0] + "'");
        return;
      }
      String prefix = VOLUMES.get(name[1] + "/" + name[2]);
      if (prefix == null) {
        error(exchange, 404, "Catalog 'raw' has no volume " + name[1] + "." + name[2]);
        return;
      }
      ObjectNode location = JSON.createObjectNode();
      location.put("bucket", BUCKET);
      location.put("prefix", prefix);
      location.put("endpoint", base());
      location.put("region", "us-east-1");
      json(exchange, 200, location);
      return;
    }
    JsonNode request = JSON.readTree(exchange.getRequestBody());
    String method = request.path("method").asText();
    if (!writer && !method.equals("GET") && !method.equals("HEAD")) {
      error(exchange, 403, "A reader token signs reads only");
      return;
    }
    signedWith.add(token);
    ObjectNode headers = ((ObjectNode) request.path("headers")).deepCopy();
    headers.set("Authorization", JSON.createArrayNode().add("Fake " + token));
    headers.set("X-Amz-Date", JSON.createArrayNode().add("20261219T000000Z"));
    if (!headers.has("x-amz-content-sha256")) {
      headers.set("X-Amz-Content-SHA256", JSON.createArrayNode().add("UNSIGNED-PAYLOAD"));
    }
    ObjectNode answer = JSON.createObjectNode();
    answer.put("uri", request.path("uri").asText());
    answer.set("headers", headers);
    json(exchange, 200, answer);
  }

  private void exchange(HttpExchange exchange) throws IOException {
    String form = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
    if (!form.contains("grant_type=urn%3Aietf%3Aparams%3Aoauth%3Agrant-type%3Atoken-exchange")) {
      json(exchange, 400, JSON.createObjectNode().put("error", "unsupported_grant_type"));
      return;
    }
    exchanges.incrementAndGet();
    json(exchange, 200, JSON.createObjectNode().put("access_token", jwt(600)));
  }

  // The object storage.

  private void storage(HttpExchange exchange) throws IOException {
    String authorization = exchange.getRequestHeaders().getFirst("Authorization");
    if (authorization == null || !authorization.startsWith("Fake ")) {
      s3Error(exchange, 403, "AccessDenied", null);
      return;
    }
    String path = exchange.getRequestURI().getPath();
    String key = path.length() > BUCKET.length() + 2 ? path.substring(BUCKET.length() + 2) : "";
    Map<String, String> query = query(exchange.getRequestURI().getRawQuery());
    String method = exchange.getRequestMethod();
    requests.add(method + " " + (key.isEmpty() ? "?" + query : key));
    if (key.isEmpty()) {
      if (method.equals("GET")) {
        list(exchange, query);
      } else if (method.equals("POST") && query.containsKey("delete")) {
        deleteObjects(exchange);
      } else {
        s3Error(exchange, 400, "InvalidRequest", null);
      }
      return;
    }
    switch (method) {
      case "HEAD" -> {
        Stored stored = objects.get(key);
        if (stored == null) {
          exchange.sendResponseHeaders(404, -1);
        } else {
          exchange.getResponseHeaders().set("Content-Length", String.valueOf(stored.bytes().length));
          exchange.getResponseHeaders().set("Last-Modified", httpDate(stored.modified()));
          exchange.sendResponseHeaders(200, -1);
        }
        exchange.close();
      }
      case "GET" -> get(exchange, key);
      case "PUT" -> put(exchange, key, query);
      case "POST" -> post(exchange, key, query);
      case "DELETE" -> {
        if (query.containsKey("uploadId")) {
          uploads.remove(query.get("uploadId"));
        } else {
          objects.remove(key);
        }
        exchange.sendResponseHeaders(204, -1);
        exchange.close();
      }
      default -> s3Error(exchange, 405, "MethodNotAllowed", key);
    }
  }

  private void get(HttpExchange exchange, String key) throws IOException {
    Stored stored = objects.get(key);
    if (stored == null) {
      s3Error(exchange, 404, "NoSuchKey", key);
      return;
    }
    String range = exchange.getRequestHeaders().getFirst("Range");
    int from = range == null ? 0 : Integer.parseInt(range.substring(6, range.length() - 1));
    if (from >= stored.bytes().length && from > 0) {
      s3Error(exchange, 416, "InvalidRange", key);
      return;
    }
    byte[] bytes = java.util.Arrays.copyOfRange(stored.bytes(), from, stored.bytes().length);
    send(exchange, range == null ? 200 : 206, bytes);
  }

  private void put(HttpExchange exchange, String key, Map<String, String> query)
      throws IOException {
    byte[] body = exchange.getRequestBody().readAllBytes();
    String copy = exchange.getRequestHeaders().getFirst("x-amz-copy-source");
    if (copy != null) {
      String source = URI.create("/" + copy).getPath().substring(1);
      Stored stored = objects.get(source.substring(BUCKET.length() + 1));
      if (!source.startsWith(BUCKET + "/") || stored == null) {
        s3Error(exchange, 404, "NoSuchKey", source);
        return;
      }
      objects.put(key, new Stored(stored.bytes(), Instant.now()));
      send(exchange, 200, "<CopyObjectResult></CopyObjectResult>".getBytes(StandardCharsets.UTF_8));
    } else if (query.containsKey("uploadId")) {
      int number = Integer.parseInt(query.get("partNumber"));
      uploads.get(query.get("uploadId")).put(number, body);
      exchange.getResponseHeaders().set("ETag", "\"part-" + number + "\"");
      send(exchange, 200, new byte[0]);
    } else {
      objects.put(key, new Stored(body, Instant.now()));
      send(exchange, 200, new byte[0]);
    }
  }

  private void post(HttpExchange exchange, String key, Map<String, String> query)
      throws IOException {
    exchange.getRequestBody().readAllBytes();
    if (query.containsKey("uploads")) {
      String id = "upload-" + uploadIds.incrementAndGet();
      uploads.put(id, new TreeMap<>());
      send(exchange, 200, xml("<InitiateMultipartUploadResult><UploadId>" + id + "</UploadId>"
          + "</InitiateMultipartUploadResult>"));
      return;
    }
    Map<Integer, byte[]> parts = uploads.remove(query.get("uploadId"));
    ByteArrayOutputStream whole = new ByteArrayOutputStream();
    parts.values().forEach(whole::writeBytes);
    objects.put(key, new Stored(whole.toByteArray(), Instant.now()));
    send(exchange, 200, xml("<CompleteMultipartUploadResult></CompleteMultipartUploadResult>"));
  }

  private void list(HttpExchange exchange, Map<String, String> query) throws IOException {
    String prefix = query.getOrDefault("prefix", "");
    String delimiter = query.get("delimiter");
    String after = query.get("continuation-token");
    int max = Math.min(pageSize, Integer.parseInt(query.getOrDefault("max-keys", "1000")));
    List<String> contents = new ArrayList<>();
    Map<String, Boolean> prefixes = new LinkedHashMap<>();
    String last = null;
    boolean truncated = false;
    for (String key : objects.tailMap(prefix, true).keySet()) {
      if (!key.startsWith(prefix)) {
        break;
      }
      if (after != null && (key.compareTo(after) <= 0 || (after.endsWith("/") && key.startsWith(after)))) {
        continue;
      }
      String rest = key.substring(prefix.length());
      int cut = delimiter == null ? -1 : rest.indexOf(delimiter);
      String entry = cut < 0 ? key : prefix + rest.substring(0, cut + delimiter.length());
      if (cut >= 0 && prefixes.containsKey(entry)) {
        continue;
      }
      if (contents.size() + prefixes.size() == max) {
        truncated = true;
        break;
      }
      if (cut < 0) {
        contents.add(key);
      } else {
        prefixes.put(entry, true);
      }
      last = entry;
    }
    StringBuilder xml = new StringBuilder("<ListBucketResult xmlns=\"http://s3.amazonaws.com/doc/2006-03-01/\">");
    xml.append("<IsTruncated>").append(truncated).append("</IsTruncated>");
    for (String key : contents) {
      Stored stored = objects.get(key);
      xml.append("<Contents><Key>").append(escape(key)).append("</Key><LastModified>")
          .append(stored.modified()).append("</LastModified><Size>")
          .append(stored.bytes().length).append("</Size></Contents>");
    }
    for (String common : prefixes.keySet()) {
      xml.append("<CommonPrefixes><Prefix>").append(escape(common)).append("</Prefix></CommonPrefixes>");
    }
    if (truncated) {
      xml.append("<NextContinuationToken>").append(escape(last)).append("</NextContinuationToken>");
    }
    send(exchange, 200, xml(xml.append("</ListBucketResult>").toString()));
  }

  private void deleteObjects(HttpExchange exchange) throws IOException {
    byte[] body = exchange.getRequestBody().readAllBytes();
    String sha256 = exchange.getRequestHeaders().getFirst("x-amz-content-sha256");
    String md5 = exchange.getRequestHeaders().getFirst("Content-MD5");
    try {
      String expected = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(body));
      String expectedMd5 =
          Base64.getEncoder().encodeToString(MessageDigest.getInstance("MD5").digest(body));
      if (!expected.equals(sha256) || !expectedMd5.equals(md5)) {
        s3Error(exchange, 400, "BadDigest", null);
        return;
      }
    } catch (java.security.NoSuchAlgorithmException e) {
      throw new IOException(e);
    }
    Matcher keys = KEY.matcher(new String(body, StandardCharsets.UTF_8));
    while (keys.find()) {
      objects.remove(unescape(keys.group(1)));
    }
    send(exchange, 200, xml("<DeleteResult></DeleteResult>"));
  }

  // Helpers.

  private static String bearer(HttpExchange exchange) {
    String authorization = exchange.getRequestHeaders().getFirst("Authorization");
    return authorization != null && authorization.startsWith("Bearer ")
        ? authorization.substring(7)
        : null;
  }

  private static Map<String, String> query(String raw) {
    Map<String, String> query = new LinkedHashMap<>();
    if (raw == null || raw.isEmpty()) {
      return query;
    }
    for (String pair : raw.split("&")) {
      int equals = pair.indexOf('=');
      String name = equals < 0 ? pair : pair.substring(0, equals);
      String value = equals < 0 ? "" : pair.substring(equals + 1);
      query.put(VolumePath.percentDecoded(name), VolumePath.percentDecoded(value));
    }
    return query;
  }

  private static void error(HttpExchange exchange, int status, String message) throws IOException {
    ObjectNode error = JSON.createObjectNode();
    error.putObject("error").put("message", message).put("type", "Error").put("code", status);
    json(exchange, status, error);
  }

  private static void s3Error(HttpExchange exchange, int status, String code, String key)
      throws IOException {
    // As S3 answers: with the key and the bucket, which the file system never shows.
    send(exchange, status, xml("<Error><Code>" + code + "</Code><Message>" + code + " on " + BUCKET
        + "</Message><Key>" + (key == null ? "" : escape(key)) + "</Key></Error>"));
  }

  private static void json(HttpExchange exchange, int status, JsonNode body) throws IOException {
    exchange.getResponseHeaders().set("Content-Type", "application/json");
    send(exchange, status, JSON.writeValueAsBytes(body));
  }

  private static void send(HttpExchange exchange, int status, byte[] body) throws IOException {
    exchange.sendResponseHeaders(status, body.length == 0 ? -1 : body.length);
    try (OutputStream out = exchange.getResponseBody()) {
      out.write(body);
    }
  }

  private static byte[] xml(String text) {
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>" + text).getBytes(StandardCharsets.UTF_8);
  }

  private static String escape(String text) {
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;");
  }

  private static String unescape(String text) {
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&");
  }

  private static String httpDate(Instant instant) {
    return DateTimeFormatter.RFC_1123_DATE_TIME.format(instant.atZone(ZoneOffset.UTC));
  }

  private static String encode(String text) {
    return Base64.getUrlEncoder().withoutPadding().encodeToString(text.getBytes(StandardCharsets.UTF_8));
  }
}
