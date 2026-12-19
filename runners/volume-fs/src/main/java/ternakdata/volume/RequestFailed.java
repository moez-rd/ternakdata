package ternakdata.volume;

import java.io.FileNotFoundException;
import java.io.IOException;
import java.nio.file.AccessDeniedException;
import java.util.regex.Pattern;

/**
 * A request to the volume signer or the object storage that failed. Its message is safe to
 * show: no volume id, bucket or key, which {@link #at} replaces with the logical path.
 */
final class RequestFailed extends IOException {

  private static final long serialVersionUID = 1L;
  // Volume ids and bucket names (ternakdata-<catalog id>) stay inside Ternakdata.
  private static final Pattern ID =
      Pattern.compile("[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}");

  // The HTTP status, or 0 when there was no answer.
  final int status;

  RequestFailed(int status, String reason) {
    super(ID.matcher(reason).replaceAll("…"));
    this.status = status;
  }

  /** A connection lost while reading an answer: the error's own message may hold a URL. */
  static RequestFailed lost(IOException error) {
    return error instanceof RequestFailed failed
        ? failed
        : new RequestFailed(
            0, "Lost the connection to the object storage (" + error.getClass().getSimpleName() + ")");
  }

  /** {@code error} as it concerns {@code path}: what Spark shows. */
  static IOException at(Object path, IOException error) {
    if (!(error instanceof RequestFailed failed)) {
      return error;
    }
    return switch (failed.status) {
      case 404 -> new FileNotFoundException(path + ": " + failed.getMessage());
      case 401, 403 -> new AccessDeniedException(path.toString(), null, failed.getMessage());
      default -> new IOException(path + ": " + failed.getMessage());
    };
  }
}
