//! A local OTLP/HTTP collector for a simulated node: accepts `POST /v1/metrics` and
//! `POST /v1/logs` (`http/protobuf`) and appends every request body to one file, undecoded.
//!
//! Lighthouse exports its measurement events and bandwidth counters over OTLP only. Inside a
//! Shadow simulation there is no collector to send them to, so the nodes that are profiled run
//! this next to the beacon node and export to `127.0.0.1`. Decoding happens after the run
//! (`scripts/otlp_decode.py`).
//!
//! Record format, little-endian: `u64` receive time in Unix nanoseconds (the simulated clock
//! under Shadow), `u32` path length, path, `u32` body length, body.
//!
//! No dependencies and blocking I/O with one thread per connection: it has to run under
//! Shadow, and a node opens a handful of connections.
//!
//! usage: otlp-sink <listen address> <output file>

use std::fs::File;
use std::io::{BufRead, BufReader, BufWriter, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::{Arc, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};

const MAX_BODY: usize = 64 * 1024 * 1024;

fn main() {
    let mut args = std::env::args().skip(1);
    let (Some(address), Some(path)) = (args.next(), args.next()) else {
        eprintln!("usage: otlp-sink <listen address> <output file>");
        std::process::exit(2);
    };
    let listener = TcpListener::bind(&address).unwrap_or_else(|error| {
        eprintln!("otlp-sink: cannot listen on {address}: {error}");
        std::process::exit(1);
    });
    let file = File::create(&path).unwrap_or_else(|error| {
        eprintln!("otlp-sink: cannot create {path}: {error}");
        std::process::exit(1);
    });
    let output = Arc::new(Mutex::new(BufWriter::new(file)));
    eprintln!("otlp-sink: listening on {address}, writing {path}");
    for stream in listener.incoming() {
        match stream {
            Ok(stream) => {
                let output = Arc::clone(&output);
                std::thread::spawn(move || {
                    if let Err(error) = serve(stream, &output) {
                        eprintln!("otlp-sink: connection ended: {error}");
                    }
                });
            }
            Err(error) => eprintln!("otlp-sink: accept failed: {error}"),
        }
    }
}

/// Serves requests on one connection until the peer closes it.
fn serve(stream: TcpStream, output: &Mutex<BufWriter<File>>) -> std::io::Result<()> {
    stream.set_nodelay(true)?;
    let mut reader = BufReader::new(stream.try_clone()?);
    let mut stream = stream;
    loop {
        let mut request_line = String::new();
        if reader.read_line(&mut request_line)? == 0 {
            return Ok(());
        }
        let mut parts = request_line.split_whitespace();
        let method = parts.next().unwrap_or_default().to_owned();
        let path = parts.next().unwrap_or_default().to_owned();

        let mut content_length = None;
        let mut chunked = false;
        let mut close = false;
        loop {
            let mut line = String::new();
            if reader.read_line(&mut line)? == 0 {
                return Ok(());
            }
            let line = line.trim_end();
            if line.is_empty() {
                break;
            }
            if let Some((name, value)) = line.split_once(':') {
                let value = value.trim();
                match name.trim().to_ascii_lowercase().as_str() {
                    "content-length" => content_length = value.parse::<usize>().ok(),
                    "transfer-encoding" => chunked = value.eq_ignore_ascii_case("chunked"),
                    "connection" => close = value.eq_ignore_ascii_case("close"),
                    _ => {}
                }
            }
        }

        let body = if chunked {
            read_chunked(&mut reader)?
        } else {
            let length = content_length.unwrap_or(0);
            if length > MAX_BODY {
                return respond(&mut stream, "413 Payload Too Large", true);
            }
            let mut body = vec![0; length];
            reader.read_exact(&mut body)?;
            body
        };

        if method != "POST" {
            respond(&mut stream, "405 Method Not Allowed", close)?;
        } else {
            let now = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map(|elapsed| elapsed.as_nanos() as u64)
                .unwrap_or(0);
            {
                let mut output = output.lock().unwrap_or_else(|error| error.into_inner());
                output.write_all(&now.to_le_bytes())?;
                output.write_all(&(path.len() as u32).to_le_bytes())?;
                output.write_all(path.as_bytes())?;
                output.write_all(&(body.len() as u32).to_le_bytes())?;
                output.write_all(&body)?;
                output.flush()?;
            }
            // An empty Export*ServiceResponse is zero bytes of protobuf.
            respond(&mut stream, "200 OK", close)?;
        }
        if close {
            return Ok(());
        }
    }
}

fn read_chunked(reader: &mut BufReader<TcpStream>) -> std::io::Result<Vec<u8>> {
    let mut body = Vec::new();
    loop {
        let mut size_line = String::new();
        reader.read_line(&mut size_line)?;
        let size =
            usize::from_str_radix(size_line.trim().split(';').next().unwrap_or_default(), 16)
                .map_err(|_| {
                    std::io::Error::new(std::io::ErrorKind::InvalidData, "bad chunk size")
                })?;
        if size == 0 {
            // Trailers, then the empty line.
            loop {
                let mut line = String::new();
                if reader.read_line(&mut line)? == 0 || line.trim_end().is_empty() {
                    return Ok(body);
                }
            }
        }
        if body.len() + size > MAX_BODY {
            return Err(std::io::Error::new(
                std::io::ErrorKind::InvalidData,
                "body too large",
            ));
        }
        let start = body.len();
        body.resize(start + size, 0);
        reader.read_exact(&mut body[start..])?;
        let mut crlf = [0; 2];
        reader.read_exact(&mut crlf)?;
    }
}

fn respond(stream: &mut TcpStream, status: &str, close: bool) -> std::io::Result<()> {
    let connection = if close { "close" } else { "keep-alive" };
    write!(
        stream,
        "HTTP/1.1 {status}\r\nContent-Type: application/x-protobuf\r\nContent-Length: 0\r\nConnection: {connection}\r\n\r\n"
    )?;
    stream.flush()
}
