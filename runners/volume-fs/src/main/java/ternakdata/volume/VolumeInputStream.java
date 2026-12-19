package ternakdata.volume;

import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import org.apache.hadoop.fs.FSInputStream;
import org.apache.hadoop.fs.FileSystem;

/**
 * A file's bytes, read with one GET from where the reader is, opened again after a seek
 * that skipping cannot cover, or after a lost connection.
 */
final class VolumeInputStream extends FSInputStream {

  // A seek this far ahead reads on rather than opening the file again.
  private static final long SKIP = 128 * 1024;

  private final ObjectStorage storage;
  private final String key;
  private final long length;
  private final VolumePath path;
  private final FileSystem.Statistics statistics;
  private InputStream body;
  // Where the body is; where the reader wants to be.
  private long bodyAt;
  private long position;
  private boolean closed;

  VolumeInputStream(
      ObjectStorage storage,
      String key,
      long length,
      VolumePath path,
      FileSystem.Statistics statistics) {
    this.storage = storage;
    this.key = key;
    this.length = length;
    this.path = path;
    this.statistics = statistics;
  }

  @Override
  public synchronized void seek(long target) throws IOException {
    checkOpen();
    if (target < 0) {
      throw new EOFException(path + ": cannot seek to " + target);
    }
    if (target > length) {
      throw new EOFException(path + ": cannot seek past its end, to " + target);
    }
    position = target;
  }

  @Override
  public synchronized long getPos() {
    return position;
  }

  @Override
  public boolean seekToNewSource(long target) {
    return false;
  }

  @Override
  public synchronized int read() throws IOException {
    byte[] one = new byte[1];
    return read(one, 0, 1) < 0 ? -1 : one[0] & 0xff;
  }

  @Override
  public synchronized int read(byte[] buffer, int offset, int count) throws IOException {
    checkOpen();
    if (count == 0) {
      return 0;
    }
    if (position >= length) {
      return -1;
    }
    for (int attempt = 1; ; attempt++) {
      try {
        InputStream in = at(position);
        int read = in == null ? -1 : in.read(buffer, offset, count);
        if (read < 0) {
          // The file ended before its length: it changed since it was opened.
          throw new EOFException(path + ": ended at " + position + " of " + length + " bytes");
        }
        position += read;
        bodyAt = position;
        if (statistics != null) {
          statistics.incrementBytesRead(read);
        }
        return read;
      } catch (EOFException e) {
        dropBody();
        throw e;
      } catch (IOException e) {
        dropBody();
        if (attempt == 2) {
          throw RequestFailed.at(path, RequestFailed.lost(e));
        }
      }
    }
  }

  @Override
  public synchronized int available() throws IOException {
    checkOpen();
    return (int) Math.min(Integer.MAX_VALUE, length - position);
  }

  @Override
  public synchronized void close() throws IOException {
    closed = true;
    dropBody();
    super.close();
  }

  /** The body, at {@code target}: the one open if it is there or a short skip before it. */
  private InputStream at(long target) throws IOException {
    if (body != null && target >= bodyAt && target - bodyAt <= SKIP) {
      try {
        body.skipNBytes(target - bodyAt);
        bodyAt = target;
        return body;
      } catch (EOFException e) {
        dropBody();
      }
    }
    dropBody();
    body = storage.get(key, target);
    bodyAt = target;
    return body;
  }

  private void dropBody() {
    if (body != null) {
      try {
        body.close();
      } catch (IOException e) {
        // Nothing more is read from it.
      }
      body = null;
    }
  }

  private void checkOpen() throws IOException {
    if (closed) {
      throw new IOException(path + ": the stream is closed");
    }
  }
}
