package ternakdata.volume;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.io.InterruptedIOException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Base64;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/**
 * A catalog's token, as the session's settings give it ({@code spark.sql.catalog.<catalog>.token}):
 * a run's or a query session's. A run token is renewed by token exchange (RFC 8693) at the
 * control plane once it nears its end, as Spark renews it for the catalog, so a long query
 * outlives it. A query session's outlasts its query and is never renewed.
 */
final class CatalogToken {

  private static final ObjectMapper JSON = new ObjectMapper();
  private static final String TOKEN_EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange";
  private static final String ACCESS_TOKEN = "urn:ietf:params:oauth:token-type:access_token";
  // Renewed when this little is left.
  private static final long RENEW_BEFORE_SECONDS = 60;
  // One per token given, shared by the file systems a query makes with it: each is
  // renewed once, not once for each.
  private static final Map<String, CatalogToken> GIVEN = new ConcurrentHashMap<>();
  private static final int KEEP = 256;

  private final HttpClient http;
  // Where to renew it, or null to never renew it.
  private final URI exchange;
  private String value;
  private long expires;

  private CatalogToken(HttpClient http, String value, URI exchange) {
    this.http = http;
    this.value = value;
    this.exchange = exchange;
    this.expires = expiry(value);
  }

  static CatalogToken of(HttpClient http, String value, URI exchange) {
    if (GIVEN.size() > KEEP) {
      long now = now();
      GIVEN.values().removeIf(token -> token.expires < now);
    }
    return GIVEN.computeIfAbsent(value, given -> new CatalogToken(http, given, exchange));
  }

  /** The token to send now, renewed first if it is about to expire and can be. */
  synchronized String value() throws IOException {
    if (exchange != null && expires - now() < RENEW_BEFORE_SECONDS) {
      renew();
    }
    return value;
  }

  private void renew() throws IOException {
    String form =
        "grant_type="
            + encode(TOKEN_EXCHANGE)
            + "&subject_token="
            + encode(value)
            + "&subject_token_type="
            + encode(ACCESS_TOKEN);
    HttpRequest request =
        HttpRequest.newBuilder(exchange)
            .timeout(Duration.ofSeconds(30))
            .header("Content-Type", "application/x-www-form-urlencoded")
            .POST(HttpRequest.BodyPublishers.ofString(form))
            .build();
    HttpResponse<String> response;
    try {
      response = http.send(request, HttpResponse.BodyHandlers.ofString());
    } catch (InterruptedException e) {
      Thread.currentThread().interrupt();
      throw new InterruptedIOException("Renewing a catalog token was interrupted");
    } catch (IOException e) {
      throw new RequestFailed(0, "Could not reach the token exchange to renew the catalog token");
    }
    JsonNode answer = parse(response.body());
    if (response.statusCode() != 200 || !answer.path("access_token").isTextual()) {
      String why = answer.path("error_description").asText("HTTP " + response.statusCode());
      throw new RequestFailed(401, "The catalog token could not be renewed: " + why);
    }
    value = answer.get("access_token").asText();
    expires = expiry(value);
  }

  /** When a JWT expires (exp, in seconds), read without checking it: the control plane does. */
  static long expiry(String token) {
    String[] parts = token.split("\\.");
    if (parts.length != 3) {
      return Long.MAX_VALUE;
    }
    try {
      JsonNode exp = JSON.readTree(Base64.getUrlDecoder().decode(parts[1])).path("exp");
      return exp.canConvertToLong() ? exp.asLong() : Long.MAX_VALUE;
    } catch (IOException | IllegalArgumentException e) {
      return Long.MAX_VALUE;
    }
  }

  private static JsonNode parse(String body) {
    try {
      JsonNode node = JSON.readTree(body);
      return node == null ? JSON.missingNode() : node;
    } catch (IOException e) {
      return JSON.missingNode();
    }
  }

  private static long now() {
    return System.currentTimeMillis() / 1000;
  }

  private static String encode(String text) {
    return URLEncoder.encode(text, StandardCharsets.UTF_8);
  }
}
