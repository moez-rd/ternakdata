package ternakdata.volume;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.IOException;
import java.io.InterruptedIOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/**
 * The control plane's volume signer (control_plane/volumes/signer_router.py), as Spark
 * reaches it: where a volume's files are, and the signature of each S3 request for them.
 * It answers only for the catalog of the token, and signs writes only for a writer's.
 */
final class VolumeSigner {

  /** Where a volume's files are: keys under {@code prefix} in {@code bucket}. */
  record Location(String bucket, String prefix, String endpoint, String region) {}

  /** A request to send as it was signed. */
  record Signed(URI uri, Map<String, List<String>> headers) {}

  private static final ObjectMapper JSON = new ObjectMapper();
  private static final Duration TIMEOUT = Duration.ofSeconds(30);
  // A volume keeps its id until it is deleted: a short while is safe.
  private static final long LOCATION_SECONDS = 30;
  private static final Map<String, Located> LOCATIONS = new ConcurrentHashMap<>();
  private static final int KEEP = 1024;

  private record Located(Location location, long until) {}

  private final HttpClient http;
  // Without a trailing slash: http://control-plane:8000/volume-signer
  private final String base;

  VolumeSigner(HttpClient http, String base) {
    this.http = http;
    this.base = base.endsWith("/") ? base.substring(0, base.length() - 1) : base;
  }

  Location locate(String token, String catalog, String namespace, String volume)
      throws IOException {
    String name = catalog + "/" + namespace + "/" + volume;
    String key = base + " " + token + " " + name;
    long now = System.currentTimeMillis();
    Located known = LOCATIONS.get(key);
    if (known != null && known.until > now) {
      return known.location;
    }
    HttpRequest request =
        HttpRequest.newBuilder(URI.create(base + "/v1/volumes/" + name))
            .timeout(TIMEOUT)
            .header("Authorization", "Bearer " + token)
            .GET()
            .build();
    JsonNode answer = send(request);
    Location location =
        new Location(
            answer.path("bucket").asText(),
            answer.path("prefix").asText(),
            answer.path("endpoint").asText(),
            answer.path("region").asText());
    if (LOCATIONS.size() > KEEP) {
      LOCATIONS.values().removeIf(located -> located.until <= now);
    }
    LOCATIONS.put(key, new Located(location, now + LOCATION_SECONDS * 1000));
    return location;
  }

  /**
   * The signature for a request: {@code headers} are the ones to sign, {@code body} is given
   * for DeleteObjects only, whose keys the signer checks.
   */
  Signed sign(
      String token,
      String method,
      URI uri,
      String region,
      Map<String, List<String>> headers,
      String body)
      throws IOException {
    ObjectNode request = JSON.createObjectNode();
    request.put("method", method);
    request.put("region", region);
    request.put("uri", uri.toString());
    request.set("headers", JSON.valueToTree(headers));
    request.set("properties", JSON.createObjectNode());
    if (body != null) {
      request.put("body", body);
    }
    JsonNode answer =
        send(
            HttpRequest.newBuilder(URI.create(base + "/v1/aws/s3/sign"))
                .timeout(TIMEOUT)
                .header("Authorization", "Bearer " + token)
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(request)))
                .build());
    Map<String, List<String>> signed = new LinkedHashMap<>();
    answer
        .path("headers")
        .properties()
        .forEach(
            header -> {
              List<String> values = new ArrayList<>();
              header.getValue().forEach(value -> values.add(value.asText()));
              signed.put(header.getKey(), values);
            });
    return new Signed(URI.create(answer.path("uri").asText(uri.toString())), signed);
  }

  private JsonNode send(HttpRequest request) throws IOException {
    HttpResponse<String> response;
    try {
      response = http.send(request, HttpResponse.BodyHandlers.ofString());
    } catch (InterruptedException e) {
      Thread.currentThread().interrupt();
      throw new InterruptedIOException("A request to the volume signer was interrupted");
    } catch (IOException e) {
      throw new RequestFailed(
          0, "Could not reach the volume signer (" + e.getClass().getSimpleName() + ")");
    }
    JsonNode answer;
    try {
      answer = JSON.readTree(response.body());
    } catch (IOException e) {
      answer = null;
    }
    if (answer == null) {
      answer = JSON.missingNode();
    }
    if (response.statusCode() != 200) {
      String message = answer.path("error").path("message").asText("");
      throw new RequestFailed(
          response.statusCode(),
          message.isEmpty()
              ? "The volume signer answered HTTP " + response.statusCode()
              : message);
    }
    return answer;
  }
}
