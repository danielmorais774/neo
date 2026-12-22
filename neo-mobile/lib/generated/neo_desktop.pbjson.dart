// This is a generated file - do not edit.
//
// Generated from neo_desktop.proto.

// @dart = 3.3

// ignore_for_file: annotate_overrides, camel_case_types, comment_references
// ignore_for_file: constant_identifier_names
// ignore_for_file: curly_braces_in_flow_control_structures
// ignore_for_file: deprecated_member_use_from_same_package, library_prefixes
// ignore_for_file: non_constant_identifier_names, prefer_relative_imports
// ignore_for_file: unused_import

import 'dart:convert' as $convert;
import 'dart:core' as $core;
import 'dart:typed_data' as $typed_data;

@$core.Deprecated('Use subscribeRequestDescriptor instead')
const SubscribeRequest$json = {
  '1': 'SubscribeRequest',
  '2': [
    {'1': 'user_id', '3': 1, '4': 1, '5': 9, '10': 'userId'},
  ],
};

/// Descriptor for `SubscribeRequest`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List subscribeRequestDescriptor = $convert.base64Decode(
    'ChBTdWJzY3JpYmVSZXF1ZXN0EhcKB3VzZXJfaWQYASABKAlSBnVzZXJJZA==');

@$core.Deprecated('Use notificationDescriptor instead')
const Notification$json = {
  '1': 'Notification',
  '2': [
    {'1': 'id', '3': 1, '4': 1, '5': 9, '10': 'id'},
    {'1': 'user_id', '3': 2, '4': 1, '5': 9, '10': 'userId'},
    {'1': 'mission_id', '3': 3, '4': 1, '5': 9, '10': 'missionId'},
    {'1': 'kind', '3': 4, '4': 1, '5': 9, '10': 'kind'},
    {'1': 'title', '3': 5, '4': 1, '5': 9, '10': 'title'},
    {'1': 'body', '3': 6, '4': 1, '5': 9, '10': 'body'},
    {'1': 'payload_json', '3': 7, '4': 1, '5': 9, '10': 'payloadJson'},
    {'1': 'created_at_unix', '3': 8, '4': 1, '5': 3, '10': 'createdAtUnix'},
  ],
};

/// Descriptor for `Notification`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List notificationDescriptor = $convert.base64Decode(
    'CgxOb3RpZmljYXRpb24SDgoCaWQYASABKAlSAmlkEhcKB3VzZXJfaWQYAiABKAlSBnVzZXJJZB'
    'IdCgptaXNzaW9uX2lkGAMgASgJUgltaXNzaW9uSWQSEgoEa2luZBgEIAEoCVIEa2luZBIUCgV0'
    'aXRsZRgFIAEoCVIFdGl0bGUSEgoEYm9keRgGIAEoCVIEYm9keRIhCgxwYXlsb2FkX2pzb24YBy'
    'ABKAlSC3BheWxvYWRKc29uEiYKD2NyZWF0ZWRfYXRfdW5peBgIIAEoA1INY3JlYXRlZEF0VW5p'
    'eA==');

@$core.Deprecated('Use ackRequestDescriptor instead')
const AckRequest$json = {
  '1': 'AckRequest',
  '2': [
    {'1': 'notification_id', '3': 1, '4': 1, '5': 9, '10': 'notificationId'},
    {'1': 'acked', '3': 2, '4': 1, '5': 8, '10': 'acked'},
  ],
};

/// Descriptor for `AckRequest`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List ackRequestDescriptor = $convert.base64Decode(
    'CgpBY2tSZXF1ZXN0EicKD25vdGlmaWNhdGlvbl9pZBgBIAEoCVIObm90aWZpY2F0aW9uSWQSFA'
    'oFYWNrZWQYAiABKAhSBWFja2Vk');

@$core.Deprecated('Use ackResponseDescriptor instead')
const AckResponse$json = {
  '1': 'AckResponse',
};

/// Descriptor for `AckResponse`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List ackResponseDescriptor =
    $convert.base64Decode('CgtBY2tSZXNwb25zZQ==');

@$core.Deprecated('Use missionPromptResponseDescriptor instead')
const MissionPromptResponse$json = {
  '1': 'MissionPromptResponse',
  '2': [
    {'1': 'mission_id', '3': 1, '4': 1, '5': 9, '10': 'missionId'},
    {'1': 'user_answer', '3': 2, '4': 1, '5': 9, '10': 'userAnswer'},
    {'1': 'approved', '3': 3, '4': 1, '5': 8, '10': 'approved'},
    {'1': 'edited_text', '3': 4, '4': 1, '5': 9, '10': 'editedText'},
  ],
};

/// Descriptor for `MissionPromptResponse`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List missionPromptResponseDescriptor = $convert.base64Decode(
    'ChVNaXNzaW9uUHJvbXB0UmVzcG9uc2USHQoKbWlzc2lvbl9pZBgBIAEoCVIJbWlzc2lvbklkEh'
    '8KC3VzZXJfYW5zd2VyGAIgASgJUgp1c2VyQW5zd2VyEhoKCGFwcHJvdmVkGAMgASgIUghhcHBy'
    'b3ZlZBIfCgtlZGl0ZWRfdGV4dBgEIAEoCVIKZWRpdGVkVGV4dA==');

@$core.Deprecated('Use missionPromptAckDescriptor instead')
const MissionPromptAck$json = {
  '1': 'MissionPromptAck',
  '2': [
    {'1': 'ok', '3': 1, '4': 1, '5': 8, '10': 'ok'},
    {'1': 'message', '3': 2, '4': 1, '5': 9, '10': 'message'},
  ],
};

/// Descriptor for `MissionPromptAck`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List missionPromptAckDescriptor = $convert.base64Decode(
    'ChBNaXNzaW9uUHJvbXB0QWNrEg4KAm9rGAEgASgIUgJvaxIYCgdtZXNzYWdlGAIgASgJUgdtZX'
    'NzYWdl');

@$core.Deprecated('Use desktopMessageDescriptor instead')
const DesktopMessage$json = {
  '1': 'DesktopMessage',
  '2': [
    {'1': 'session_id', '3': 1, '4': 1, '5': 9, '10': 'sessionId'},
    {'1': 'user_id', '3': 6, '4': 1, '5': 9, '10': 'userId'},
    {
      '1': 'user_input',
      '3': 2,
      '4': 1,
      '5': 11,
      '6': '.neo.desktop.UserInput',
      '9': 0,
      '10': 'userInput'
    },
    {
      '1': 'tool_result',
      '3': 3,
      '4': 1,
      '5': 11,
      '6': '.neo.desktop.ToolResult',
      '9': 0,
      '10': 'toolResult'
    },
    {
      '1': 'command_approval',
      '3': 4,
      '4': 1,
      '5': 11,
      '6': '.neo.desktop.CommandApproval',
      '9': 0,
      '10': 'commandApproval'
    },
    {
      '1': 'keep_alive',
      '3': 5,
      '4': 1,
      '5': 11,
      '6': '.neo.desktop.KeepAlive',
      '9': 0,
      '10': 'keepAlive'
    },
  ],
  '8': [
    {'1': 'content'},
  ],
};

/// Descriptor for `DesktopMessage`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List desktopMessageDescriptor = $convert.base64Decode(
    'Cg5EZXNrdG9wTWVzc2FnZRIdCgpzZXNzaW9uX2lkGAEgASgJUglzZXNzaW9uSWQSFwoHdXNlcl'
    '9pZBgGIAEoCVIGdXNlcklkEjcKCnVzZXJfaW5wdXQYAiABKAsyFi5uZW8uZGVza3RvcC5Vc2Vy'
    'SW5wdXRIAFIJdXNlcklucHV0EjoKC3Rvb2xfcmVzdWx0GAMgASgLMhcubmVvLmRlc2t0b3AuVG'
    '9vbFJlc3VsdEgAUgp0b29sUmVzdWx0EkkKEGNvbW1hbmRfYXBwcm92YWwYBCABKAsyHC5uZW8u'
    'ZGVza3RvcC5Db21tYW5kQXBwcm92YWxIAFIPY29tbWFuZEFwcHJvdmFsEjcKCmtlZXBfYWxpdm'
    'UYBSABKAsyFi5uZW8uZGVza3RvcC5LZWVwQWxpdmVIAFIJa2VlcEFsaXZlQgkKB2NvbnRlbnQ=');

@$core.Deprecated('Use userInputDescriptor instead')
const UserInput$json = {
  '1': 'UserInput',
  '2': [
    {'1': 'message', '3': 1, '4': 1, '5': 9, '10': 'message'},
    {
      '1': 'metadata',
      '3': 2,
      '4': 3,
      '5': 11,
      '6': '.neo.desktop.UserInput.MetadataEntry',
      '10': 'metadata'
    },
  ],
  '3': [UserInput_MetadataEntry$json],
};

@$core.Deprecated('Use userInputDescriptor instead')
const UserInput_MetadataEntry$json = {
  '1': 'MetadataEntry',
  '2': [
    {'1': 'key', '3': 1, '4': 1, '5': 9, '10': 'key'},
    {'1': 'value', '3': 2, '4': 1, '5': 9, '10': 'value'},
  ],
  '7': {'7': true},
};

/// Descriptor for `UserInput`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List userInputDescriptor = $convert.base64Decode(
    'CglVc2VySW5wdXQSGAoHbWVzc2FnZRgBIAEoCVIHbWVzc2FnZRJACghtZXRhZGF0YRgCIAMoCz'
    'IkLm5lby5kZXNrdG9wLlVzZXJJbnB1dC5NZXRhZGF0YUVudHJ5UghtZXRhZGF0YRo7Cg1NZXRh'
    'ZGF0YUVudHJ5EhAKA2tleRgBIAEoCVIDa2V5EhQKBXZhbHVlGAIgASgJUgV2YWx1ZToCOAE=');

@$core.Deprecated('Use toolResultDescriptor instead')
const ToolResult$json = {
  '1': 'ToolResult',
  '2': [
    {'1': 'tool_call_id', '3': 1, '4': 1, '5': 9, '10': 'toolCallId'},
    {'1': 'tool_name', '3': 2, '4': 1, '5': 9, '10': 'toolName'},
    {'1': 'success', '3': 3, '4': 1, '5': 8, '10': 'success'},
    {'1': 'result', '3': 4, '4': 1, '5': 9, '10': 'result'},
    {'1': 'error', '3': 5, '4': 1, '5': 9, '10': 'error'},
  ],
};

/// Descriptor for `ToolResult`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List toolResultDescriptor = $convert.base64Decode(
    'CgpUb29sUmVzdWx0EiAKDHRvb2xfY2FsbF9pZBgBIAEoCVIKdG9vbENhbGxJZBIbCgl0b29sX2'
    '5hbWUYAiABKAlSCHRvb2xOYW1lEhgKB3N1Y2Nlc3MYAyABKAhSB3N1Y2Nlc3MSFgoGcmVzdWx0'
    'GAQgASgJUgZyZXN1bHQSFAoFZXJyb3IYBSABKAlSBWVycm9y');

@$core.Deprecated('Use commandApprovalDescriptor instead')
const CommandApproval$json = {
  '1': 'CommandApproval',
  '2': [
    {'1': 'command_id', '3': 1, '4': 1, '5': 9, '10': 'commandId'},
    {'1': 'approved', '3': 2, '4': 1, '5': 8, '10': 'approved'},
  ],
};

/// Descriptor for `CommandApproval`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List commandApprovalDescriptor = $convert.base64Decode(
    'Cg9Db21tYW5kQXBwcm92YWwSHQoKY29tbWFuZF9pZBgBIAEoCVIJY29tbWFuZElkEhoKCGFwcH'
    'JvdmVkGAIgASgIUghhcHByb3ZlZA==');

@$core.Deprecated('Use keepAliveDescriptor instead')
const KeepAlive$json = {
  '1': 'KeepAlive',
  '2': [
    {'1': 'timestamp', '3': 1, '4': 1, '5': 3, '10': 'timestamp'},
  ],
};

/// Descriptor for `KeepAlive`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List keepAliveDescriptor = $convert
    .base64Decode('CglLZWVwQWxpdmUSHAoJdGltZXN0YW1wGAEgASgDUgl0aW1lc3RhbXA=');

@$core.Deprecated('Use coreMessageDescriptor instead')
const CoreMessage$json = {
  '1': 'CoreMessage',
  '2': [
    {'1': 'session_id', '3': 1, '4': 1, '5': 9, '10': 'sessionId'},
    {
      '1': 'thinking',
      '3': 2,
      '4': 1,
      '5': 11,
      '6': '.neo.desktop.AgentThinking',
      '9': 0,
      '10': 'thinking'
    },
    {
      '1': 'tool_request',
      '3': 3,
      '4': 1,
      '5': 11,
      '6': '.neo.desktop.ToolRequest',
      '9': 0,
      '10': 'toolRequest'
    },
    {
      '1': 'command_request',
      '3': 4,
      '4': 1,
      '5': 11,
      '6': '.neo.desktop.CommandRequest',
      '9': 0,
      '10': 'commandRequest'
    },
    {
      '1': 'response',
      '3': 5,
      '4': 1,
      '5': 11,
      '6': '.neo.desktop.AgentResponse',
      '9': 0,
      '10': 'response'
    },
    {
      '1': 'error',
      '3': 6,
      '4': 1,
      '5': 11,
      '6': '.neo.desktop.ErrorMessage',
      '9': 0,
      '10': 'error'
    },
    {
      '1': 'iteration',
      '3': 7,
      '4': 1,
      '5': 11,
      '6': '.neo.desktop.IterationUpdate',
      '9': 0,
      '10': 'iteration'
    },
    {
      '1': 'plan_update',
      '3': 8,
      '4': 1,
      '5': 11,
      '6': '.neo.desktop.PlanUpdate',
      '9': 0,
      '10': 'planUpdate'
    },
  ],
  '8': [
    {'1': 'content'},
  ],
};

/// Descriptor for `CoreMessage`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List coreMessageDescriptor = $convert.base64Decode(
    'CgtDb3JlTWVzc2FnZRIdCgpzZXNzaW9uX2lkGAEgASgJUglzZXNzaW9uSWQSOAoIdGhpbmtpbm'
    'cYAiABKAsyGi5uZW8uZGVza3RvcC5BZ2VudFRoaW5raW5nSABSCHRoaW5raW5nEj0KDHRvb2xf'
    'cmVxdWVzdBgDIAEoCzIYLm5lby5kZXNrdG9wLlRvb2xSZXF1ZXN0SABSC3Rvb2xSZXF1ZXN0Ek'
    'YKD2NvbW1hbmRfcmVxdWVzdBgEIAEoCzIbLm5lby5kZXNrdG9wLkNvbW1hbmRSZXF1ZXN0SABS'
    'DmNvbW1hbmRSZXF1ZXN0EjgKCHJlc3BvbnNlGAUgASgLMhoubmVvLmRlc2t0b3AuQWdlbnRSZX'
    'Nwb25zZUgAUghyZXNwb25zZRIxCgVlcnJvchgGIAEoCzIZLm5lby5kZXNrdG9wLkVycm9yTWVz'
    'c2FnZUgAUgVlcnJvchI8CglpdGVyYXRpb24YByABKAsyHC5uZW8uZGVza3RvcC5JdGVyYXRpb2'
    '5VcGRhdGVIAFIJaXRlcmF0aW9uEjoKC3BsYW5fdXBkYXRlGAggASgLMhcubmVvLmRlc2t0b3Au'
    'UGxhblVwZGF0ZUgAUgpwbGFuVXBkYXRlQgkKB2NvbnRlbnQ=');

@$core.Deprecated('Use agentThinkingDescriptor instead')
const AgentThinking$json = {
  '1': 'AgentThinking',
  '2': [
    {'1': 'message', '3': 1, '4': 1, '5': 9, '10': 'message'},
    {'1': 'iteration', '3': 2, '4': 1, '5': 5, '10': 'iteration'},
    {'1': 'tool_name', '3': 3, '4': 1, '5': 9, '10': 'toolName'},
  ],
};

/// Descriptor for `AgentThinking`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List agentThinkingDescriptor = $convert.base64Decode(
    'Cg1BZ2VudFRoaW5raW5nEhgKB21lc3NhZ2UYASABKAlSB21lc3NhZ2USHAoJaXRlcmF0aW9uGA'
    'IgASgFUglpdGVyYXRpb24SGwoJdG9vbF9uYW1lGAMgASgJUgh0b29sTmFtZQ==');

@$core.Deprecated('Use toolRequestDescriptor instead')
const ToolRequest$json = {
  '1': 'ToolRequest',
  '2': [
    {'1': 'tool_call_id', '3': 1, '4': 1, '5': 9, '10': 'toolCallId'},
    {'1': 'tool_name', '3': 2, '4': 1, '5': 9, '10': 'toolName'},
    {'1': 'arguments', '3': 3, '4': 1, '5': 9, '10': 'arguments'},
    {
      '1': 'requires_approval',
      '3': 4,
      '4': 1,
      '5': 8,
      '10': 'requiresApproval'
    },
  ],
};

/// Descriptor for `ToolRequest`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List toolRequestDescriptor = $convert.base64Decode(
    'CgtUb29sUmVxdWVzdBIgCgx0b29sX2NhbGxfaWQYASABKAlSCnRvb2xDYWxsSWQSGwoJdG9vbF'
    '9uYW1lGAIgASgJUgh0b29sTmFtZRIcCglhcmd1bWVudHMYAyABKAlSCWFyZ3VtZW50cxIrChFy'
    'ZXF1aXJlc19hcHByb3ZhbBgEIAEoCFIQcmVxdWlyZXNBcHByb3ZhbA==');

@$core.Deprecated('Use commandRequestDescriptor instead')
const CommandRequest$json = {
  '1': 'CommandRequest',
  '2': [
    {'1': 'command_id', '3': 1, '4': 1, '5': 9, '10': 'commandId'},
    {'1': 'command', '3': 2, '4': 1, '5': 9, '10': 'command'},
    {'1': 'explanation', '3': 3, '4': 1, '5': 9, '10': 'explanation'},
    {'1': 'is_background', '3': 4, '4': 1, '5': 8, '10': 'isBackground'},
  ],
};

/// Descriptor for `CommandRequest`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List commandRequestDescriptor = $convert.base64Decode(
    'Cg5Db21tYW5kUmVxdWVzdBIdCgpjb21tYW5kX2lkGAEgASgJUgljb21tYW5kSWQSGAoHY29tbW'
    'FuZBgCIAEoCVIHY29tbWFuZBIgCgtleHBsYW5hdGlvbhgDIAEoCVILZXhwbGFuYXRpb24SIwoN'
    'aXNfYmFja2dyb3VuZBgEIAEoCFIMaXNCYWNrZ3JvdW5k');

@$core.Deprecated('Use agentResponseDescriptor instead')
const AgentResponse$json = {
  '1': 'AgentResponse',
  '2': [
    {'1': 'message', '3': 1, '4': 1, '5': 9, '10': 'message'},
    {'1': 'is_final', '3': 2, '4': 1, '5': 8, '10': 'isFinal'},
    {'1': 'total_iterations', '3': 3, '4': 1, '5': 5, '10': 'totalIterations'},
    {
      '1': 'voice',
      '3': 4,
      '4': 1,
      '5': 11,
      '6': '.neo.desktop.VoiceSettings',
      '10': 'voice'
    },
    {
      '1': 'segments',
      '3': 5,
      '4': 3,
      '5': 11,
      '6': '.neo.desktop.SpeechSegment',
      '10': 'segments'
    },
    {
      '1': 'files',
      '3': 6,
      '4': 3,
      '5': 11,
      '6': '.neo.desktop.FileRef',
      '10': 'files'
    },
    {
      '1': 'jobs',
      '3': 7,
      '4': 3,
      '5': 11,
      '6': '.neo.desktop.JobRef',
      '10': 'jobs'
    },
  ],
};

/// Descriptor for `AgentResponse`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List agentResponseDescriptor = $convert.base64Decode(
    'Cg1BZ2VudFJlc3BvbnNlEhgKB21lc3NhZ2UYASABKAlSB21lc3NhZ2USGQoIaXNfZmluYWwYAi'
    'ABKAhSB2lzRmluYWwSKQoQdG90YWxfaXRlcmF0aW9ucxgDIAEoBVIPdG90YWxJdGVyYXRpb25z'
    'EjAKBXZvaWNlGAQgASgLMhoubmVvLmRlc2t0b3AuVm9pY2VTZXR0aW5nc1IFdm9pY2USNgoIc2'
    'VnbWVudHMYBSADKAsyGi5uZW8uZGVza3RvcC5TcGVlY2hTZWdtZW50UghzZWdtZW50cxIqCgVm'
    'aWxlcxgGIAMoCzIULm5lby5kZXNrdG9wLkZpbGVSZWZSBWZpbGVzEicKBGpvYnMYByADKAsyEy'
    '5uZW8uZGVza3RvcC5Kb2JSZWZSBGpvYnM=');

@$core.Deprecated('Use jobRefDescriptor instead')
const JobRef$json = {
  '1': 'JobRef',
  '2': [
    {'1': 'id', '3': 1, '4': 1, '5': 9, '10': 'id'},
    {'1': 'kind', '3': 2, '4': 1, '5': 9, '10': 'kind'},
  ],
};

/// Descriptor for `JobRef`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List jobRefDescriptor = $convert.base64Decode(
    'CgZKb2JSZWYSDgoCaWQYASABKAlSAmlkEhIKBGtpbmQYAiABKAlSBGtpbmQ=');

@$core.Deprecated('Use fileRefDescriptor instead')
const FileRef$json = {
  '1': 'FileRef',
  '2': [
    {'1': 'id', '3': 1, '4': 1, '5': 9, '10': 'id'},
    {'1': 'name', '3': 2, '4': 1, '5': 9, '10': 'name'},
    {'1': 'size_bytes', '3': 3, '4': 1, '5': 3, '10': 'sizeBytes'},
  ],
};

/// Descriptor for `FileRef`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List fileRefDescriptor = $convert.base64Decode(
    'CgdGaWxlUmVmEg4KAmlkGAEgASgJUgJpZBISCgRuYW1lGAIgASgJUgRuYW1lEh0KCnNpemVfYn'
    'l0ZXMYAyABKANSCXNpemVCeXRlcw==');

@$core.Deprecated('Use speechSegmentDescriptor instead')
const SpeechSegment$json = {
  '1': 'SpeechSegment',
  '2': [
    {'1': 'text', '3': 1, '4': 1, '5': 9, '10': 'text'},
    {
      '1': 'voice',
      '3': 2,
      '4': 1,
      '5': 11,
      '6': '.neo.desktop.VoiceSettings',
      '10': 'voice'
    },
  ],
};

/// Descriptor for `SpeechSegment`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List speechSegmentDescriptor = $convert.base64Decode(
    'Cg1TcGVlY2hTZWdtZW50EhIKBHRleHQYASABKAlSBHRleHQSMAoFdm9pY2UYAiABKAsyGi5uZW'
    '8uZGVza3RvcC5Wb2ljZVNldHRpbmdzUgV2b2ljZQ==');

@$core.Deprecated('Use voiceSettingsDescriptor instead')
const VoiceSettings$json = {
  '1': 'VoiceSettings',
  '2': [
    {'1': 'engine', '3': 1, '4': 1, '5': 9, '10': 'engine'},
    {'1': 'voice', '3': 2, '4': 1, '5': 9, '10': 'voice'},
    {'1': 'language', '3': 3, '4': 1, '5': 9, '10': 'language'},
    {'1': 'label', '3': 4, '4': 1, '5': 9, '10': 'label'},
  ],
};

/// Descriptor for `VoiceSettings`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List voiceSettingsDescriptor = $convert.base64Decode(
    'Cg1Wb2ljZVNldHRpbmdzEhYKBmVuZ2luZRgBIAEoCVIGZW5naW5lEhQKBXZvaWNlGAIgASgJUg'
    'V2b2ljZRIaCghsYW5ndWFnZRgDIAEoCVIIbGFuZ3VhZ2USFAoFbGFiZWwYBCABKAlSBWxhYmVs');

@$core.Deprecated('Use errorMessageDescriptor instead')
const ErrorMessage$json = {
  '1': 'ErrorMessage',
  '2': [
    {'1': 'error', '3': 1, '4': 1, '5': 9, '10': 'error'},
    {'1': 'details', '3': 2, '4': 1, '5': 9, '10': 'details'},
  ],
};

/// Descriptor for `ErrorMessage`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List errorMessageDescriptor = $convert.base64Decode(
    'CgxFcnJvck1lc3NhZ2USFAoFZXJyb3IYASABKAlSBWVycm9yEhgKB2RldGFpbHMYAiABKAlSB2'
    'RldGFpbHM=');

@$core.Deprecated('Use iterationUpdateDescriptor instead')
const IterationUpdate$json = {
  '1': 'IterationUpdate',
  '2': [
    {'1': 'current', '3': 1, '4': 1, '5': 5, '10': 'current'},
    {'1': 'max', '3': 2, '4': 1, '5': 5, '10': 'max'},
  ],
};

/// Descriptor for `IterationUpdate`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List iterationUpdateDescriptor = $convert.base64Decode(
    'Cg9JdGVyYXRpb25VcGRhdGUSGAoHY3VycmVudBgBIAEoBVIHY3VycmVudBIQCgNtYXgYAiABKA'
    'VSA21heA==');

@$core.Deprecated('Use planUpdateDescriptor instead')
const PlanUpdate$json = {
  '1': 'PlanUpdate',
  '2': [
    {'1': 'plan_id', '3': 1, '4': 1, '5': 9, '10': 'planId'},
    {'1': 'goal', '3': 2, '4': 1, '5': 9, '10': 'goal'},
    {
      '1': 'steps',
      '3': 3,
      '4': 3,
      '5': 11,
      '6': '.neo.desktop.PlanStepInfo',
      '10': 'steps'
    },
    {'1': 'current_step', '3': 4, '4': 1, '5': 5, '10': 'currentStep'},
    {'1': 'status', '3': 5, '4': 1, '5': 9, '10': 'status'},
    {'1': 'parent_plan_id', '3': 6, '4': 1, '5': 9, '10': 'parentPlanId'},
  ],
};

/// Descriptor for `PlanUpdate`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List planUpdateDescriptor = $convert.base64Decode(
    'CgpQbGFuVXBkYXRlEhcKB3BsYW5faWQYASABKAlSBnBsYW5JZBISCgRnb2FsGAIgASgJUgRnb2'
    'FsEi8KBXN0ZXBzGAMgAygLMhkubmVvLmRlc2t0b3AuUGxhblN0ZXBJbmZvUgVzdGVwcxIhCgxj'
    'dXJyZW50X3N0ZXAYBCABKAVSC2N1cnJlbnRTdGVwEhYKBnN0YXR1cxgFIAEoCVIGc3RhdHVzEi'
    'QKDnBhcmVudF9wbGFuX2lkGAYgASgJUgxwYXJlbnRQbGFuSWQ=');

@$core.Deprecated('Use planStepInfoDescriptor instead')
const PlanStepInfo$json = {
  '1': 'PlanStepInfo',
  '2': [
    {'1': 'id', '3': 1, '4': 1, '5': 9, '10': 'id'},
    {'1': 'index', '3': 2, '4': 1, '5': 5, '10': 'index'},
    {'1': 'description', '3': 3, '4': 1, '5': 9, '10': 'description'},
    {'1': 'tool_name', '3': 4, '4': 1, '5': 9, '10': 'toolName'},
    {'1': 'status', '3': 5, '4': 1, '5': 9, '10': 'status'},
    {'1': 'result_summary', '3': 6, '4': 1, '5': 9, '10': 'resultSummary'},
    {'1': 'error', '3': 7, '4': 1, '5': 9, '10': 'error'},
  ],
};

/// Descriptor for `PlanStepInfo`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List planStepInfoDescriptor = $convert.base64Decode(
    'CgxQbGFuU3RlcEluZm8SDgoCaWQYASABKAlSAmlkEhQKBWluZGV4GAIgASgFUgVpbmRleBIgCg'
    'tkZXNjcmlwdGlvbhgDIAEoCVILZGVzY3JpcHRpb24SGwoJdG9vbF9uYW1lGAQgASgJUgh0b29s'
    'TmFtZRIWCgZzdGF0dXMYBSABKAlSBnN0YXR1cxIlCg5yZXN1bHRfc3VtbWFyeRgGIAEoCVINcm'
    'VzdWx0U3VtbWFyeRIUCgVlcnJvchgHIAEoCVIFZXJyb3I=');

@$core.Deprecated('Use healthCheckRequestDescriptor instead')
const HealthCheckRequest$json = {
  '1': 'HealthCheckRequest',
};

/// Descriptor for `HealthCheckRequest`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List healthCheckRequestDescriptor =
    $convert.base64Decode('ChJIZWFsdGhDaGVja1JlcXVlc3Q=');

@$core.Deprecated('Use healthCheckResponseDescriptor instead')
const HealthCheckResponse$json = {
  '1': 'HealthCheckResponse',
  '2': [
    {'1': 'healthy', '3': 1, '4': 1, '5': 8, '10': 'healthy'},
    {'1': 'version', '3': 2, '4': 1, '5': 9, '10': 'version'},
    {
      '1': 'status',
      '3': 3,
      '4': 3,
      '5': 11,
      '6': '.neo.desktop.HealthCheckResponse.StatusEntry',
      '10': 'status'
    },
  ],
  '3': [HealthCheckResponse_StatusEntry$json],
};

@$core.Deprecated('Use healthCheckResponseDescriptor instead')
const HealthCheckResponse_StatusEntry$json = {
  '1': 'StatusEntry',
  '2': [
    {'1': 'key', '3': 1, '4': 1, '5': 9, '10': 'key'},
    {'1': 'value', '3': 2, '4': 1, '5': 9, '10': 'value'},
  ],
  '7': {'7': true},
};

/// Descriptor for `HealthCheckResponse`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List healthCheckResponseDescriptor = $convert.base64Decode(
    'ChNIZWFsdGhDaGVja1Jlc3BvbnNlEhgKB2hlYWx0aHkYASABKAhSB2hlYWx0aHkSGAoHdmVyc2'
    'lvbhgCIAEoCVIHdmVyc2lvbhJECgZzdGF0dXMYAyADKAsyLC5uZW8uZGVza3RvcC5IZWFsdGhD'
    'aGVja1Jlc3BvbnNlLlN0YXR1c0VudHJ5UgZzdGF0dXMaOQoLU3RhdHVzRW50cnkSEAoDa2V5GA'
    'EgASgJUgNrZXkSFAoFdmFsdWUYAiABKAlSBXZhbHVlOgI4AQ==');

@$core.Deprecated('Use deviceInfoDescriptor instead')
const DeviceInfo$json = {
  '1': 'DeviceInfo',
  '2': [
    {'1': 'device_id', '3': 1, '4': 1, '5': 9, '10': 'deviceId'},
    {'1': 'device_type', '3': 2, '4': 1, '5': 9, '10': 'deviceType'},
    {'1': 'model', '3': 3, '4': 1, '5': 9, '10': 'model'},
    {'1': 'os_platform', '3': 4, '4': 1, '5': 9, '10': 'osPlatform'},
    {'1': 'os_version', '3': 5, '4': 1, '5': 9, '10': 'osVersion'},
    {'1': 'client_version', '3': 6, '4': 1, '5': 9, '10': 'clientVersion'},
    {'1': 'ip_address', '3': 7, '4': 1, '5': 9, '10': 'ipAddress'},
    {'1': 'connected_at_unix', '3': 8, '4': 1, '5': 3, '10': 'connectedAtUnix'},
    {'1': 'is_current_device', '3': 9, '4': 1, '5': 8, '10': 'isCurrentDevice'},
    {'1': 'is_online', '3': 10, '4': 1, '5': 8, '10': 'isOnline'},
    {
      '1': 'last_heartbeat_unix',
      '3': 11,
      '4': 1,
      '5': 3,
      '10': 'lastHeartbeatUnix'
    },
  ],
};

/// Descriptor for `DeviceInfo`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List deviceInfoDescriptor = $convert.base64Decode(
    'CgpEZXZpY2VJbmZvEhsKCWRldmljZV9pZBgBIAEoCVIIZGV2aWNlSWQSHwoLZGV2aWNlX3R5cG'
    'UYAiABKAlSCmRldmljZVR5cGUSFAoFbW9kZWwYAyABKAlSBW1vZGVsEh8KC29zX3BsYXRmb3Jt'
    'GAQgASgJUgpvc1BsYXRmb3JtEh0KCm9zX3ZlcnNpb24YBSABKAlSCW9zVmVyc2lvbhIlCg5jbG'
    'llbnRfdmVyc2lvbhgGIAEoCVINY2xpZW50VmVyc2lvbhIdCgppcF9hZGRyZXNzGAcgASgJUglp'
    'cEFkZHJlc3MSKgoRY29ubmVjdGVkX2F0X3VuaXgYCCABKANSD2Nvbm5lY3RlZEF0VW5peBIqCh'
    'Fpc19jdXJyZW50X2RldmljZRgJIAEoCFIPaXNDdXJyZW50RGV2aWNlEhsKCWlzX29ubGluZRgK'
    'IAEoCFIIaXNPbmxpbmUSLgoTbGFzdF9oZWFydGJlYXRfdW5peBgLIAEoA1IRbGFzdEhlYXJ0Ym'
    'VhdFVuaXg=');

@$core.Deprecated('Use listConnectedDevicesRequestDescriptor instead')
const ListConnectedDevicesRequest$json = {
  '1': 'ListConnectedDevicesRequest',
  '2': [
    {'1': 'user_id', '3': 1, '4': 1, '5': 9, '10': 'userId'},
  ],
};

/// Descriptor for `ListConnectedDevicesRequest`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List listConnectedDevicesRequestDescriptor =
    $convert.base64Decode(
        'ChtMaXN0Q29ubmVjdGVkRGV2aWNlc1JlcXVlc3QSFwoHdXNlcl9pZBgBIAEoCVIGdXNlcklk');

@$core.Deprecated('Use listConnectedDevicesResponseDescriptor instead')
const ListConnectedDevicesResponse$json = {
  '1': 'ListConnectedDevicesResponse',
  '2': [
    {
      '1': 'devices',
      '3': 1,
      '4': 3,
      '5': 11,
      '6': '.neo.desktop.DeviceInfo',
      '10': 'devices'
    },
  ],
};

/// Descriptor for `ListConnectedDevicesResponse`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List listConnectedDevicesResponseDescriptor =
    $convert.base64Decode(
        'ChxMaXN0Q29ubmVjdGVkRGV2aWNlc1Jlc3BvbnNlEjEKB2RldmljZXMYASADKAsyFy5uZW8uZG'
        'Vza3RvcC5EZXZpY2VJbmZvUgdkZXZpY2Vz');

@$core.Deprecated('Use registerDeviceRequestDescriptor instead')
const RegisterDeviceRequest$json = {
  '1': 'RegisterDeviceRequest',
  '2': [
    {'1': 'device_id', '3': 1, '4': 1, '5': 9, '10': 'deviceId'},
    {'1': 'device_type', '3': 2, '4': 1, '5': 9, '10': 'deviceType'},
    {'1': 'model', '3': 3, '4': 1, '5': 9, '10': 'model'},
    {'1': 'os_platform', '3': 4, '4': 1, '5': 9, '10': 'osPlatform'},
    {'1': 'os_version', '3': 5, '4': 1, '5': 9, '10': 'osVersion'},
    {'1': 'client_version', '3': 6, '4': 1, '5': 9, '10': 'clientVersion'},
    {'1': 'ip_address', '3': 7, '4': 1, '5': 9, '10': 'ipAddress'},
    {'1': 'user_id', '3': 8, '4': 1, '5': 9, '10': 'userId'},
  ],
};

/// Descriptor for `RegisterDeviceRequest`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List registerDeviceRequestDescriptor = $convert.base64Decode(
    'ChVSZWdpc3RlckRldmljZVJlcXVlc3QSGwoJZGV2aWNlX2lkGAEgASgJUghkZXZpY2VJZBIfCg'
    'tkZXZpY2VfdHlwZRgCIAEoCVIKZGV2aWNlVHlwZRIUCgVtb2RlbBgDIAEoCVIFbW9kZWwSHwoL'
    'b3NfcGxhdGZvcm0YBCABKAlSCm9zUGxhdGZvcm0SHQoKb3NfdmVyc2lvbhgFIAEoCVIJb3NWZX'
    'JzaW9uEiUKDmNsaWVudF92ZXJzaW9uGAYgASgJUg1jbGllbnRWZXJzaW9uEh0KCmlwX2FkZHJl'
    'c3MYByABKAlSCWlwQWRkcmVzcxIXCgd1c2VyX2lkGAggASgJUgZ1c2VySWQ=');

@$core.Deprecated('Use registerDeviceResponseDescriptor instead')
const RegisterDeviceResponse$json = {
  '1': 'RegisterDeviceResponse',
  '2': [
    {'1': 'ok', '3': 1, '4': 1, '5': 8, '10': 'ok'},
  ],
};

/// Descriptor for `RegisterDeviceResponse`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List registerDeviceResponseDescriptor = $convert
    .base64Decode('ChZSZWdpc3RlckRldmljZVJlc3BvbnNlEg4KAm9rGAEgASgIUgJvaw==');

@$core.Deprecated('Use unregisterDeviceRequestDescriptor instead')
const UnregisterDeviceRequest$json = {
  '1': 'UnregisterDeviceRequest',
  '2': [
    {'1': 'device_id', '3': 1, '4': 1, '5': 9, '10': 'deviceId'},
  ],
};

/// Descriptor for `UnregisterDeviceRequest`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List unregisterDeviceRequestDescriptor =
    $convert.base64Decode(
        'ChdVbnJlZ2lzdGVyRGV2aWNlUmVxdWVzdBIbCglkZXZpY2VfaWQYASABKAlSCGRldmljZUlk');

@$core.Deprecated('Use unregisterDeviceResponseDescriptor instead')
const UnregisterDeviceResponse$json = {
  '1': 'UnregisterDeviceResponse',
  '2': [
    {'1': 'ok', '3': 1, '4': 1, '5': 8, '10': 'ok'},
  ],
};

/// Descriptor for `UnregisterDeviceResponse`. Decode as a `google.protobuf.DescriptorProto`.
final $typed_data.Uint8List unregisterDeviceResponseDescriptor = $convert
    .base64Decode('ChhVbnJlZ2lzdGVyRGV2aWNlUmVzcG9uc2USDgoCb2sYASABKAhSAm9r');
