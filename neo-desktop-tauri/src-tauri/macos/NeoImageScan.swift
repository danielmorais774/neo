import Foundation
import ImageIO
import UniformTypeIdentifiers
import Vision

private let maxFileBytes = 96 * 1024 * 1024
private let maxPixels: UInt64 = 120_000_000
private let maxAnalysisSide = 1536
private let maxOCRCharacters = 8192

private struct Request: Decodable {
    struct Thumbnail: Decodable {
        let lado_px: Int
        let qualidade: Double
    }

    enum OCR: String, Decodable {
        case rapido, preciso
    }

    let caminho: String
    let revisao: String
    let classificar: Bool
    let ocr: OCR?
    let miniatura: Thumbnail?
}

private struct Result: Encodable {
    struct Label: Encodable {
        let id: String
        let confianca: Float
    }

    let revisao: String?
    var rotulos: [Label]?
    var texto: String?
    var texto_truncado: Bool?
    var miniatura: String?
    var quadro_unico: Bool?
    var erro: String?
}

private func thumbnail(_ source: CGImageSource, side: Int) -> CGImage? {
    CGImageSourceCreateThumbnailAtIndex(source, 0, [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceShouldCacheImmediately: true,
        kCGImageSourceThumbnailMaxPixelSize: side,
    ] as CFDictionary)
}

private func jpeg(_ image: CGImage, quality: Double) -> String? {
    let bytes = NSMutableData()
    guard let destination = CGImageDestinationCreateWithData(
        bytes, UTType.jpeg.identifier as CFString, 1, nil
    ) else { return nil }
    CGImageDestinationAddImage(destination, image, [
        kCGImageDestinationLossyCompressionQuality: min(max(quality, 0.1), 1.0),
    ] as CFDictionary)
    guard CGImageDestinationFinalize(destination) else { return nil }
    return bytes.base64EncodedString()
}

private func classify(_ image: CGImage) throws -> [Result.Label] {
    let request = VNClassifyImageRequest()
    try VNImageRequestHandler(cgImage: image).perform([request])
    return (request.results ?? []).prefix(20).map {
        Result.Label(id: $0.identifier, confianca: $0.confidence)
    }
}

private func recognize(_ image: CGImage, level: Request.OCR) throws -> String {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = level == .rapido ? .fast : .accurate
    let supported = try request.supportedRecognitionLanguages()
    request.recognitionLanguages = ["pt-BR", "en-US"].filter(supported.contains)
    try VNImageRequestHandler(cgImage: image).perform([request])
    let text = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
    return text
}

private func scan(_ request: Request) -> Result {
    var result = Result(revisao: request.revisao)
    let url = URL(fileURLWithPath: request.caminho)
    guard let metadata = try? url.resourceValues(forKeys: [.isRegularFileKey, .fileSizeKey]),
          metadata.isRegularFile == true, let size = metadata.fileSize
    else {
        result.erro = "ilegivel"
        return result
    }
    guard size <= maxFileBytes else {
        result.erro = "grande_demais"
        return result
    }
    let options = [kCGImageSourceShouldCache: false] as CFDictionary
    guard let source = CGImageSourceCreateWithURL(url as CFURL, options) else {
        result.erro = "ilegivel"
        return result
    }
    guard CGImageSourceGetType(source) != nil else {
        result.erro = "formato"
        return result
    }
    guard let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, options) as? [CFString: Any],
          let width = properties[kCGImagePropertyPixelWidth] as? NSNumber,
          let height = properties[kCGImagePropertyPixelHeight] as? NSNumber
    else {
        result.erro = "ilegivel"
        return result
    }
    let (pixels, overflow) = width.uint64Value.multipliedReportingOverflow(by: height.uint64Value)
    guard !overflow, pixels <= maxPixels else {
        result.erro = "grande_demais"
        return result
    }
    result.quadro_unico = CGImageSourceGetCount(source) > 1
    if request.classificar || request.ocr != nil {
        guard let image = thumbnail(source, side: maxAnalysisSide) else {
            result.erro = "ilegivel"
            return result
        }
        if request.classificar {
            result.rotulos = try? classify(image)
        }
        if let ocr = request.ocr, let text = try? recognize(image, level: ocr) {
            let prefix = text.prefix(maxOCRCharacters)
            result.texto = String(prefix)
            result.texto_truncado = prefix.endIndex < text.endIndex
        }
        if (request.classificar && result.rotulos == nil) || (request.ocr != nil && result.texto == nil) {
            result.erro = "formato"
        }
    }
    if let settings = request.miniatura {
        let side = min(max(settings.lado_px, 32), 1024)
        result.miniatura = thumbnail(source, side: side).flatMap { jpeg($0, quality: settings.qualidade) }
        if result.miniatura == nil {
            result.erro = "ilegivel"
        }
    }
    return result
}

let encoder = JSONEncoder()
if CommandLine.arguments.dropFirst() == ["--taxonomia"] {
    let labels = try VNClassifyImageRequest().supportedIdentifiers().sorted()
    print(String(decoding: try encoder.encode(labels), as: UTF8.self))
} else {
    let decoder = JSONDecoder()
    while let line = readLine() {
        let result: Result = autoreleasepool {
            guard let request = try? decoder.decode(Request.self, from: Data(line.utf8)) else {
                return Result(revisao: nil, erro: "formato")
            }
            return scan(request)
        }
        print(String(decoding: try encoder.encode(result), as: UTF8.self))
        fflush(stdout)
    }
}
