//
//  AssociateModels.swift
//  TrueMatch
//
//  DTOs for the Agency Associate front door + approval queue, matching the
//  production API contracts (backend/app/api/v1/front_door.py,
//  chat_actions.py, outreach_templates.py). Written by Revan, 2026-12-07,
//  replacing the executor's draft models, which did not match the API.
//
//  Note: APIClient's decoder uses convertFromSnakeCase, which also rewrites
//  dictionary keys inside JSONValue objects (winner_signals may arrive as
//  winnerSignals). All result/payload lookups therefore try both spellings
//  via jsonField(_:_:).
//

import Foundation

// MARK: - JSONValue (recursive, replaces the scalar-only AnyCodable draft)

enum JSONValue: Codable, Equatable {
    case string(String)
    case number(Double)
    case bool(Bool)
    case object([String: JSONValue])
    case array([JSONValue])
    case null

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() {
            self = .null
        } else if let value = try? container.decode(Bool.self) {
            self = .bool(value)
        } else if let value = try? container.decode(Double.self) {
            self = .number(value)
        } else if let value = try? container.decode(String.self) {
            self = .string(value)
        } else if let value = try? container.decode([String: JSONValue].self) {
            self = .object(value)
        } else if let value = try? container.decode([JSONValue].self) {
            self = .array(value)
        } else {
            throw DecodingError.dataCorruptedError(
                in: container, debugDescription: "Unsupported JSON value")
        }
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .string(let value): try container.encode(value)
        case .number(let value): try container.encode(value)
        case .bool(let value): try container.encode(value)
        case .object(let value): try container.encode(value)
        case .array(let value): try container.encode(value)
        case .null: try container.encodeNil()
        }
    }

    var string: String? { if case .string(let v) = self { return v }; return nil }
    var number: Double? { if case .number(let v) = self { return v }; return nil }
    var bool: Bool? { if case .bool(let v) = self { return v }; return nil }
    var object: [String: JSONValue]? { if case .object(let v) = self { return v }; return nil }
    var array: [JSONValue]? { if case .array(let v) = self { return v }; return nil }

    /// Build from JSONSerialization output (used for edited payload JSON).
    init?(any: Any) {
        switch any {
        case is NSNull:
            self = .null
        case let string as String:
            self = .string(string)
        case let number as NSNumber:
            if CFGetTypeID(number) == CFBooleanGetTypeID() {
                self = .bool(number.boolValue)
            } else {
                self = .number(number.doubleValue)
            }
        case let dict as [String: Any]:
            var object: [String: JSONValue] = [:]
            for (key, value) in dict {
                guard let converted = JSONValue(any: value) else { return nil }
                object[key] = converted
            }
            self = .object(object)
        case let array as [Any]:
            var values: [JSONValue] = []
            for value in array {
                guard let converted = JSONValue(any: value) else { return nil }
                values.append(converted)
            }
            self = .array(values)
        default:
            return nil
        }
    }

    var prettyPrinted: String {
        guard let data = try? JSONEncoder().encode(self),
              let raw = try? JSONSerialization.jsonObject(with: data),
              let pretty = try? JSONSerialization.data(
                withJSONObject: raw, options: [.prettyPrinted, .sortedKeys]),
              let text = String(data: pretty, encoding: .utf8)
        else { return "{}" }
        return text
    }
}

/// Look up a field trying each spelling in order (snake_case, then camelCase
/// as rewritten by the decoder's key strategy).
func jsonField(_ object: [String: JSONValue], _ keys: String...) -> JSONValue? {
    for key in keys {
        if let value = object[key] { return value }
    }
    return nil
}

// MARK: - Front-door DTOs

struct IntakeProgressDTO: Codable {
    let stage: String
    let percentComplete: Double
    let missingFields: [String]
    let nextQuestion: String?
}

struct FrontDoorAction: Codable {
    let type: String
    let status: String
    let result: JSONValue?
    let tier: String?
}

struct TranscriptEntry: Codable, Identifiable {
    let role: String
    let content: String
    let ts: String
    let actions: [FrontDoorAction]?
    let progress: IntakeProgressDTO?

    var id: String { "\(ts)|\(role)|\(content.prefix(48))" }
}

struct FrontDoorSessionSummary: Codable, Identifiable {
    let sessionId: String
    let title: String
    let stage: String
    let createdAt: String
    let updatedAt: String
    let messageCount: Int

    var id: String { sessionId }
}

struct FrontDoorSessionListResponse: Codable {
    let sessions: [FrontDoorSessionSummary]
}

struct FrontDoorSessionDetail: Codable {
    let sessionId: String
    let stage: String
    let brief: JSONValue?
    let capabilityProfile: JSONValue?
    let progress: IntakeProgressDTO?
    let transcript: [TranscriptEntry]
}

struct FrontDoorChatResponse: Codable {
    let response: String
    let actions: [FrontDoorAction]
    let progress: IntakeProgressDTO
}

// MARK: - Approval queue DTOs

struct PendingActionDTO: Codable, Identifiable {
    let id: String
    let actionType: String
    let tier: String
    let status: String
    let payload: [String: JSONValue]
    let payloadVersion: Int
    let createdAt: String
    let expiresAt: String?
}

struct ExecutionDTO: Codable {
    let status: String?
    let result: JSONValue?
}

struct CompanyDTO: Codable {
    let id: String
    let name: String
    let outreachEnabled: Bool
}

struct ApproveResponseDTO: Codable {
    let actionId: String?
    let status: String?
    let execution: ExecutionDTO?
}

enum TemplatePreviewState {
    case rendered(subject: String, body: String)
    case note(String)
}
