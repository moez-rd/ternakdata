package ternakdata.volume;

import java.io.BufferedOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.net.http.HttpRequest.BodyPublishers;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

/**
 * A file being written. Its bytes gather in a local file, uploaded with one PUT when it is
 * closed; past {@code partSize}, in a multipart upload, a part each time a local file fills.
 * Nothing is in the volume before {@link #close()}.
 */
final class VolumeOutputStream extends OutputStream {

  private final ObjectStorage storage;
  private final String key;
  private final long partSize;
  private final VolumePath path;
  private final List<String> etags = new ArrayList<>();
  private Path part;
  private OutputStream out;
  private long partBytes;
  private String upload;
  private boolean closed;

  VolumeOutputStream(ObjectStorage storage, String key, long partSize, VolumePath path)
      throws IOException {
    this.storage = storage;
    this.key = key;
    this.partSize = partSize;
    this.path = path;
    newPart();
  }

  @Override
  public synchronized void write(int b) throws IOException {
    checkOpen();
    out.write(b);
    partBytes++;
    if (partBytes >= partSize) {
      sendPart();
    }
  }

  @Override
  public synchronized void write(byte[] bytes, int offset, int count) throws IOException {
    checkOpen();
    while (count > 0) {
      int now = (int) Math.min(count, partSize - partBytes);
      out.write(bytes, offset, now);
      partBytes += now;
      offset += now;
      count -= now;
      if (partBytes >= partSize) {
        sendPart();
      }
    }
  }

  @Override
  public synchronized void close() throws IOException {
    if (closed) {
      return;
    }
    closed = true;
    try {
      out.close();
      if (upload == null) {
        storage.put(key, BodyPublishers.ofFile(part));
      } else {
        if (partBytes > 0) {
          etags.add(storage.uploadPart(key, upload, etags.size() + 1, part));
        }
        storage.completeUpload(key, upload, etags);
      }
    } catch (IOException e) {
      abort();
      throw RequestFailed.at(path, e);
    } finally {
      Files.deleteIfExists(part);
    }
  }

  private void sendPart() throws IOException {
    out.close();
    try {
      if (upload == null) {
        upload = storage.startUpload(key);
      }
      etags.add(storage.uploadPart(key, upload, etags.size() + 1, part));
    } catch (IOException e) {
      closed = true;
      abort();
      Files.deleteIfExists(part);
      throw RequestFailed.at(path, e);
    }
    Files.delete(part);
    newPart();
  }

  private void newPart() throws IOException {
    part = Files.createTempFile("ternakdata-volume-", ".part");
    out = new BufferedOutputStream(Files.newOutputStream(part), 64 * 1024);
    partBytes = 0;
  }

  private void abort() {
    if (upload != null) {
      try {
        storage.abortUpload(key, upload);
      } catch (IOException e) {
        // An upload left behind is never a file of the volume.
      }
    }
  }

  private void checkOpen() throws IOException {
    if (closed) {
      throw new IOException(path + ": the stream is closed");
    }
  }
}
