// This is a generated file - do not edit.
//
// Generated from neo_desktop.proto.

// @dart = 3.3

// ignore_for_file: annotate_overrides, camel_case_types, comment_references
// ignore_for_file: constant_identifier_names
// ignore_for_file: curly_braces_in_flow_control_structures
// ignore_for_file: deprecated_member_use_from_same_package, library_prefixes
// ignore_for_file: non_constant_identifier_names, prefer_relative_imports

import 'dart:core' as $core;

import 'package:fixnum/fixnum.dart' as $fixnum;
import 'package:protobuf/protobuf.dart' as $pb;

export 'package:protobuf/protobuf.dart' show GeneratedMessageGenericExtensions;

/// Subscribe request — desktop subscreve às notificações de um user_id
class SubscribeRequest extends $pb.GeneratedMessage {
  factory SubscribeRequest({
    $core.String? userId,
  }) {
    final result = SubscribeRequest._();
    if (userId != null) result.userId = userId;
    return result;
  }

  SubscribeRequest._();

  factory SubscribeRequest.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      SubscribeRequest()..mergeFromBuffer(data, registry);
  factory SubscribeRequest.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      SubscribeRequest()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'SubscribeRequest',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: SubscribeRequest.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'userId')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  SubscribeRequest clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  SubscribeRequest copyWith(void Function(SubscribeRequest) updates) =>
      super.copyWith((message) => updates(message as SubscribeRequest))
          as SubscribeRequest;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use SubscribeRequest() / SubscribeRequest.new instead')
  static SubscribeRequest create() => SubscribeRequest._();
  static $pb.GeneratedMessage $_createMessage() => SubscribeRequest._();
  @$core.override
  SubscribeRequest createEmptyInstance() => SubscribeRequest._();
  @$core.pragma('dart2js:noInline')
  static SubscribeRequest getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<SubscribeRequest>(
          SubscribeRequest.$_createMessage);
  static SubscribeRequest? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get userId => $_getSZ(0);
  @$pb.TagNumber(1)
  set userId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasUserId() => $_has(0);
  @$pb.TagNumber(1)
  void clearUserId() => $_clearField(1);
}

/// Notificação push
class Notification extends $pb.GeneratedMessage {
  factory Notification({
    $core.String? id,
    $core.String? userId,
    $core.String? missionId,
    $core.String? kind,
    $core.String? title,
    $core.String? body,
    $core.String? payloadJson,
    $fixnum.Int64? createdAtUnix,
  }) {
    final result = Notification._();
    if (id != null) result.id = id;
    if (userId != null) result.userId = userId;
    if (missionId != null) result.missionId = missionId;
    if (kind != null) result.kind = kind;
    if (title != null) result.title = title;
    if (body != null) result.body = body;
    if (payloadJson != null) result.payloadJson = payloadJson;
    if (createdAtUnix != null) result.createdAtUnix = createdAtUnix;
    return result;
  }

  Notification._();

  factory Notification.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      Notification()..mergeFromBuffer(data, registry);
  factory Notification.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      Notification()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'Notification',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: Notification.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'id')
    ..aOS(2, _omitFieldNames ? '' : 'userId')
    ..aOS(3, _omitFieldNames ? '' : 'missionId')
    ..aOS(4, _omitFieldNames ? '' : 'kind')
    ..aOS(5, _omitFieldNames ? '' : 'title')
    ..aOS(6, _omitFieldNames ? '' : 'body')
    ..aOS(7, _omitFieldNames ? '' : 'payloadJson')
    ..aInt64(8, _omitFieldNames ? '' : 'createdAtUnix')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  Notification clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  Notification copyWith(void Function(Notification) updates) =>
      super.copyWith((message) => updates(message as Notification))
          as Notification;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use Notification() / Notification.new instead')
  static Notification create() => Notification._();
  static $pb.GeneratedMessage $_createMessage() => Notification._();
  @$core.override
  Notification createEmptyInstance() => Notification._();
  @$core.pragma('dart2js:noInline')
  static Notification getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<Notification>(
          Notification.$_createMessage);
  static Notification? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get id => $_getSZ(0);
  @$pb.TagNumber(1)
  set id($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasId() => $_has(0);
  @$pb.TagNumber(1)
  void clearId() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get userId => $_getSZ(1);
  @$pb.TagNumber(2)
  set userId($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasUserId() => $_has(1);
  @$pb.TagNumber(2)
  void clearUserId() => $_clearField(2);

  @$pb.TagNumber(3)
  $core.String get missionId => $_getSZ(2);
  @$pb.TagNumber(3)
  set missionId($core.String value) => $_setString(2, value);
  @$pb.TagNumber(3)
  $core.bool hasMissionId() => $_has(2);
  @$pb.TagNumber(3)
  void clearMissionId() => $_clearField(3);

  @$pb.TagNumber(4)
  $core.String get kind => $_getSZ(3);
  @$pb.TagNumber(4)
  set kind($core.String value) => $_setString(3, value);
  @$pb.TagNumber(4)
  $core.bool hasKind() => $_has(3);
  @$pb.TagNumber(4)
  void clearKind() => $_clearField(4);

  @$pb.TagNumber(5)
  $core.String get title => $_getSZ(4);
  @$pb.TagNumber(5)
  set title($core.String value) => $_setString(4, value);
  @$pb.TagNumber(5)
  $core.bool hasTitle() => $_has(4);
  @$pb.TagNumber(5)
  void clearTitle() => $_clearField(5);

  @$pb.TagNumber(6)
  $core.String get body => $_getSZ(5);
  @$pb.TagNumber(6)
  set body($core.String value) => $_setString(5, value);
  @$pb.TagNumber(6)
  $core.bool hasBody() => $_has(5);
  @$pb.TagNumber(6)
  void clearBody() => $_clearField(6);

  @$pb.TagNumber(7)
  $core.String get payloadJson => $_getSZ(6);
  @$pb.TagNumber(7)
  set payloadJson($core.String value) => $_setString(6, value);
  @$pb.TagNumber(7)
  $core.bool hasPayloadJson() => $_has(6);
  @$pb.TagNumber(7)
  void clearPayloadJson() => $_clearField(7);

  @$pb.TagNumber(8)
  $fixnum.Int64 get createdAtUnix => $_getI64(7);
  @$pb.TagNumber(8)
  set createdAtUnix($fixnum.Int64 value) => $_setInt64(7, value);
  @$pb.TagNumber(8)
  $core.bool hasCreatedAtUnix() => $_has(7);
  @$pb.TagNumber(8)
  void clearCreatedAtUnix() => $_clearField(8);
}

/// Ack de notificação
class AckRequest extends $pb.GeneratedMessage {
  factory AckRequest({
    $core.String? notificationId,
    $core.bool? acked,
  }) {
    final result = AckRequest._();
    if (notificationId != null) result.notificationId = notificationId;
    if (acked != null) result.acked = acked;
    return result;
  }

  AckRequest._();

  factory AckRequest.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      AckRequest()..mergeFromBuffer(data, registry);
  factory AckRequest.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      AckRequest()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'AckRequest',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: AckRequest.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'notificationId')
    ..aOB(2, _omitFieldNames ? '' : 'acked')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  AckRequest clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  AckRequest copyWith(void Function(AckRequest) updates) =>
      super.copyWith((message) => updates(message as AckRequest)) as AckRequest;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use AckRequest() / AckRequest.new instead')
  static AckRequest create() => AckRequest._();
  static $pb.GeneratedMessage $_createMessage() => AckRequest._();
  @$core.override
  AckRequest createEmptyInstance() => AckRequest._();
  @$core.pragma('dart2js:noInline')
  static AckRequest getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<AckRequest>(AckRequest.$_createMessage);
  static AckRequest? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get notificationId => $_getSZ(0);
  @$pb.TagNumber(1)
  set notificationId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasNotificationId() => $_has(0);
  @$pb.TagNumber(1)
  void clearNotificationId() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.bool get acked => $_getBF(1);
  @$pb.TagNumber(2)
  set acked($core.bool value) => $_setBool(1, value);
  @$pb.TagNumber(2)
  $core.bool hasAcked() => $_has(1);
  @$pb.TagNumber(2)
  void clearAcked() => $_clearField(2);
}

class AckResponse extends $pb.GeneratedMessage {
  factory AckResponse() => AckResponse._();

  AckResponse._();

  factory AckResponse.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      AckResponse()..mergeFromBuffer(data, registry);
  factory AckResponse.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      AckResponse()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'AckResponse',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: AckResponse.$_createMessage)
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  AckResponse clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  AckResponse copyWith(void Function(AckResponse) updates) =>
      super.copyWith((message) => updates(message as AckResponse))
          as AckResponse;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use AckResponse() / AckResponse.new instead')
  static AckResponse create() => AckResponse._();
  static $pb.GeneratedMessage $_createMessage() => AckResponse._();
  @$core.override
  AckResponse createEmptyInstance() => AckResponse._();
  @$core.pragma('dart2js:noInline')
  static AckResponse getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<AckResponse>(
          AckResponse.$_createMessage);
  static AckResponse? _defaultInstance;
}

/// Resposta do Daniel a um pedido de aprovação
class MissionPromptResponse extends $pb.GeneratedMessage {
  factory MissionPromptResponse({
    $core.String? missionId,
    $core.String? userAnswer,
    $core.bool? approved,
    $core.String? editedText,
  }) {
    final result = MissionPromptResponse._();
    if (missionId != null) result.missionId = missionId;
    if (userAnswer != null) result.userAnswer = userAnswer;
    if (approved != null) result.approved = approved;
    if (editedText != null) result.editedText = editedText;
    return result;
  }

  MissionPromptResponse._();

  factory MissionPromptResponse.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      MissionPromptResponse()..mergeFromBuffer(data, registry);
  factory MissionPromptResponse.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      MissionPromptResponse()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'MissionPromptResponse',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: MissionPromptResponse.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'missionId')
    ..aOS(2, _omitFieldNames ? '' : 'userAnswer')
    ..aOB(3, _omitFieldNames ? '' : 'approved')
    ..aOS(4, _omitFieldNames ? '' : 'editedText')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  MissionPromptResponse clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  MissionPromptResponse copyWith(
          void Function(MissionPromptResponse) updates) =>
      super.copyWith((message) => updates(message as MissionPromptResponse))
          as MissionPromptResponse;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated(
      'Use MissionPromptResponse() / MissionPromptResponse.new instead')
  static MissionPromptResponse create() => MissionPromptResponse._();
  static $pb.GeneratedMessage $_createMessage() => MissionPromptResponse._();
  @$core.override
  MissionPromptResponse createEmptyInstance() => MissionPromptResponse._();
  @$core.pragma('dart2js:noInline')
  static MissionPromptResponse getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<MissionPromptResponse>(
          MissionPromptResponse.$_createMessage);
  static MissionPromptResponse? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get missionId => $_getSZ(0);
  @$pb.TagNumber(1)
  set missionId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasMissionId() => $_has(0);
  @$pb.TagNumber(1)
  void clearMissionId() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get userAnswer => $_getSZ(1);
  @$pb.TagNumber(2)
  set userAnswer($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasUserAnswer() => $_has(1);
  @$pb.TagNumber(2)
  void clearUserAnswer() => $_clearField(2);

  @$pb.TagNumber(3)
  $core.bool get approved => $_getBF(2);
  @$pb.TagNumber(3)
  set approved($core.bool value) => $_setBool(2, value);
  @$pb.TagNumber(3)
  $core.bool hasApproved() => $_has(2);
  @$pb.TagNumber(3)
  void clearApproved() => $_clearField(3);

  @$pb.TagNumber(4)
  $core.String get editedText => $_getSZ(3);
  @$pb.TagNumber(4)
  set editedText($core.String value) => $_setString(3, value);
  @$pb.TagNumber(4)
  $core.bool hasEditedText() => $_has(3);
  @$pb.TagNumber(4)
  void clearEditedText() => $_clearField(4);
}

class MissionPromptAck extends $pb.GeneratedMessage {
  factory MissionPromptAck({
    $core.bool? ok,
    $core.String? message,
  }) {
    final result = MissionPromptAck._();
    if (ok != null) result.ok = ok;
    if (message != null) result.message = message;
    return result;
  }

  MissionPromptAck._();

  factory MissionPromptAck.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      MissionPromptAck()..mergeFromBuffer(data, registry);
  factory MissionPromptAck.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      MissionPromptAck()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'MissionPromptAck',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: MissionPromptAck.$_createMessage)
    ..aOB(1, _omitFieldNames ? '' : 'ok')
    ..aOS(2, _omitFieldNames ? '' : 'message')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  MissionPromptAck clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  MissionPromptAck copyWith(void Function(MissionPromptAck) updates) =>
      super.copyWith((message) => updates(message as MissionPromptAck))
          as MissionPromptAck;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use MissionPromptAck() / MissionPromptAck.new instead')
  static MissionPromptAck create() => MissionPromptAck._();
  static $pb.GeneratedMessage $_createMessage() => MissionPromptAck._();
  @$core.override
  MissionPromptAck createEmptyInstance() => MissionPromptAck._();
  @$core.pragma('dart2js:noInline')
  static MissionPromptAck getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<MissionPromptAck>(
          MissionPromptAck.$_createMessage);
  static MissionPromptAck? _defaultInstance;

  @$pb.TagNumber(1)
  $core.bool get ok => $_getBF(0);
  @$pb.TagNumber(1)
  set ok($core.bool value) => $_setBool(0, value);
  @$pb.TagNumber(1)
  $core.bool hasOk() => $_has(0);
  @$pb.TagNumber(1)
  void clearOk() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get message => $_getSZ(1);
  @$pb.TagNumber(2)
  set message($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasMessage() => $_has(1);
  @$pb.TagNumber(2)
  void clearMessage() => $_clearField(2);
}

enum DesktopMessage_Content {
  userInput,
  toolResult,
  commandApproval,
  keepAlive,
  notSet
}

/// Mensagens do Desktop para o Core
class DesktopMessage extends $pb.GeneratedMessage {
  factory DesktopMessage({
    $core.String? sessionId,
    UserInput? userInput,
    ToolResult? toolResult,
    CommandApproval? commandApproval,
    KeepAlive? keepAlive,
    $core.String? userId,
  }) {
    final result = DesktopMessage._();
    if (sessionId != null) result.sessionId = sessionId;
    if (userInput != null) result.userInput = userInput;
    if (toolResult != null) result.toolResult = toolResult;
    if (commandApproval != null) result.commandApproval = commandApproval;
    if (keepAlive != null) result.keepAlive = keepAlive;
    if (userId != null) result.userId = userId;
    return result;
  }

  DesktopMessage._();

  factory DesktopMessage.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      DesktopMessage()..mergeFromBuffer(data, registry);
  factory DesktopMessage.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      DesktopMessage()..mergeFromJson(json, registry);

  static const $core.Map<$core.int, DesktopMessage_Content>
      _DesktopMessage_ContentByTag = {
    2: DesktopMessage_Content.userInput,
    3: DesktopMessage_Content.toolResult,
    4: DesktopMessage_Content.commandApproval,
    5: DesktopMessage_Content.keepAlive,
    0: DesktopMessage_Content.notSet
  };
  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'DesktopMessage',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: DesktopMessage.$_createMessage)
    ..oo(0, [2, 3, 4, 5])
    ..aOS(1, _omitFieldNames ? '' : 'sessionId')
    ..aOM<UserInput>(2, _omitFieldNames ? '' : 'userInput',
        subBuilder: UserInput.$_createMessage)
    ..aOM<ToolResult>(3, _omitFieldNames ? '' : 'toolResult',
        subBuilder: ToolResult.$_createMessage)
    ..aOM<CommandApproval>(4, _omitFieldNames ? '' : 'commandApproval',
        subBuilder: CommandApproval.$_createMessage)
    ..aOM<KeepAlive>(5, _omitFieldNames ? '' : 'keepAlive',
        subBuilder: KeepAlive.$_createMessage)
    ..aOS(6, _omitFieldNames ? '' : 'userId')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  DesktopMessage clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  DesktopMessage copyWith(void Function(DesktopMessage) updates) =>
      super.copyWith((message) => updates(message as DesktopMessage))
          as DesktopMessage;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use DesktopMessage() / DesktopMessage.new instead')
  static DesktopMessage create() => DesktopMessage._();
  static $pb.GeneratedMessage $_createMessage() => DesktopMessage._();
  @$core.override
  DesktopMessage createEmptyInstance() => DesktopMessage._();
  @$core.pragma('dart2js:noInline')
  static DesktopMessage getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<DesktopMessage>(
          DesktopMessage.$_createMessage);
  static DesktopMessage? _defaultInstance;

  @$pb.TagNumber(2)
  @$pb.TagNumber(3)
  @$pb.TagNumber(4)
  @$pb.TagNumber(5)
  DesktopMessage_Content whichContent() =>
      _DesktopMessage_ContentByTag[$_whichOneof(0)]!;
  @$pb.TagNumber(2)
  @$pb.TagNumber(3)
  @$pb.TagNumber(4)
  @$pb.TagNumber(5)
  void clearContent() => $_clearField($_whichOneof(0));

  @$pb.TagNumber(1)
  $core.String get sessionId => $_getSZ(0);
  @$pb.TagNumber(1)
  set sessionId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasSessionId() => $_has(0);
  @$pb.TagNumber(1)
  void clearSessionId() => $_clearField(1);

  @$pb.TagNumber(2)
  UserInput get userInput => $_getN(1);
  @$pb.TagNumber(2)
  set userInput(UserInput value) => $_setField(2, value);
  @$pb.TagNumber(2)
  $core.bool hasUserInput() => $_has(1);
  @$pb.TagNumber(2)
  void clearUserInput() => $_clearField(2);
  @$pb.TagNumber(2)
  UserInput ensureUserInput() => $_ensure(1);

  @$pb.TagNumber(3)
  ToolResult get toolResult => $_getN(2);
  @$pb.TagNumber(3)
  set toolResult(ToolResult value) => $_setField(3, value);
  @$pb.TagNumber(3)
  $core.bool hasToolResult() => $_has(2);
  @$pb.TagNumber(3)
  void clearToolResult() => $_clearField(3);
  @$pb.TagNumber(3)
  ToolResult ensureToolResult() => $_ensure(2);

  @$pb.TagNumber(4)
  CommandApproval get commandApproval => $_getN(3);
  @$pb.TagNumber(4)
  set commandApproval(CommandApproval value) => $_setField(4, value);
  @$pb.TagNumber(4)
  $core.bool hasCommandApproval() => $_has(3);
  @$pb.TagNumber(4)
  void clearCommandApproval() => $_clearField(4);
  @$pb.TagNumber(4)
  CommandApproval ensureCommandApproval() => $_ensure(3);

  @$pb.TagNumber(5)
  KeepAlive get keepAlive => $_getN(4);
  @$pb.TagNumber(5)
  set keepAlive(KeepAlive value) => $_setField(5, value);
  @$pb.TagNumber(5)
  $core.bool hasKeepAlive() => $_has(4);
  @$pb.TagNumber(5)
  void clearKeepAlive() => $_clearField(5);
  @$pb.TagNumber(5)
  KeepAlive ensureKeepAlive() => $_ensure(4);

  @$pb.TagNumber(6)
  $core.String get userId => $_getSZ(5);
  @$pb.TagNumber(6)
  set userId($core.String value) => $_setString(5, value);
  @$pb.TagNumber(6)
  $core.bool hasUserId() => $_has(5);
  @$pb.TagNumber(6)
  void clearUserId() => $_clearField(6);
}

class UserInput extends $pb.GeneratedMessage {
  factory UserInput({
    $core.String? message,
    $core.Iterable<$core.MapEntry<$core.String, $core.String>>? metadata,
  }) {
    final result = UserInput._();
    if (message != null) result.message = message;
    if (metadata != null) result.metadata.addEntries(metadata);
    return result;
  }

  UserInput._();

  factory UserInput.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      UserInput()..mergeFromBuffer(data, registry);
  factory UserInput.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      UserInput()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'UserInput',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: UserInput.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'message')
    ..m<$core.String, $core.String>(2, _omitFieldNames ? '' : 'metadata',
        entryClassName: 'UserInput.MetadataEntry',
        keyFieldType: $pb.PbFieldType.OS,
        valueFieldType: $pb.PbFieldType.OS,
        packageName: const $pb.PackageName('neo.desktop'))
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  UserInput clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  UserInput copyWith(void Function(UserInput) updates) =>
      super.copyWith((message) => updates(message as UserInput)) as UserInput;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use UserInput() / UserInput.new instead')
  static UserInput create() => UserInput._();
  static $pb.GeneratedMessage $_createMessage() => UserInput._();
  @$core.override
  UserInput createEmptyInstance() => UserInput._();
  @$core.pragma('dart2js:noInline')
  static UserInput getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<UserInput>(UserInput.$_createMessage);
  static UserInput? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get message => $_getSZ(0);
  @$pb.TagNumber(1)
  set message($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasMessage() => $_has(0);
  @$pb.TagNumber(1)
  void clearMessage() => $_clearField(1);

  @$pb.TagNumber(2)
  $pb.PbMap<$core.String, $core.String> get metadata => $_getMap(1);
}

class ToolResult extends $pb.GeneratedMessage {
  factory ToolResult({
    $core.String? toolCallId,
    $core.String? toolName,
    $core.bool? success,
    $core.String? result,
    $core.String? error,
  }) {
    final result$ = ToolResult._();
    if (toolCallId != null) result$.toolCallId = toolCallId;
    if (toolName != null) result$.toolName = toolName;
    if (success != null) result$.success = success;
    if (result != null) result$.result = result;
    if (error != null) result$.error = error;
    return result$;
  }

  ToolResult._();

  factory ToolResult.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      ToolResult()..mergeFromBuffer(data, registry);
  factory ToolResult.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      ToolResult()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'ToolResult',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: ToolResult.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'toolCallId')
    ..aOS(2, _omitFieldNames ? '' : 'toolName')
    ..aOB(3, _omitFieldNames ? '' : 'success')
    ..aOS(4, _omitFieldNames ? '' : 'result')
    ..aOS(5, _omitFieldNames ? '' : 'error')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  ToolResult clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  ToolResult copyWith(void Function(ToolResult) updates) =>
      super.copyWith((message) => updates(message as ToolResult)) as ToolResult;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use ToolResult() / ToolResult.new instead')
  static ToolResult create() => ToolResult._();
  static $pb.GeneratedMessage $_createMessage() => ToolResult._();
  @$core.override
  ToolResult createEmptyInstance() => ToolResult._();
  @$core.pragma('dart2js:noInline')
  static ToolResult getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<ToolResult>(ToolResult.$_createMessage);
  static ToolResult? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get toolCallId => $_getSZ(0);
  @$pb.TagNumber(1)
  set toolCallId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasToolCallId() => $_has(0);
  @$pb.TagNumber(1)
  void clearToolCallId() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get toolName => $_getSZ(1);
  @$pb.TagNumber(2)
  set toolName($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasToolName() => $_has(1);
  @$pb.TagNumber(2)
  void clearToolName() => $_clearField(2);

  @$pb.TagNumber(3)
  $core.bool get success => $_getBF(2);
  @$pb.TagNumber(3)
  set success($core.bool value) => $_setBool(2, value);
  @$pb.TagNumber(3)
  $core.bool hasSuccess() => $_has(2);
  @$pb.TagNumber(3)
  void clearSuccess() => $_clearField(3);

  @$pb.TagNumber(4)
  $core.String get result => $_getSZ(3);
  @$pb.TagNumber(4)
  set result($core.String value) => $_setString(3, value);
  @$pb.TagNumber(4)
  $core.bool hasResult() => $_has(3);
  @$pb.TagNumber(4)
  void clearResult() => $_clearField(4);

  @$pb.TagNumber(5)
  $core.String get error => $_getSZ(4);
  @$pb.TagNumber(5)
  set error($core.String value) => $_setString(4, value);
  @$pb.TagNumber(5)
  $core.bool hasError() => $_has(4);
  @$pb.TagNumber(5)
  void clearError() => $_clearField(5);
}

class CommandApproval extends $pb.GeneratedMessage {
  factory CommandApproval({
    $core.String? commandId,
    $core.bool? approved,
  }) {
    final result = CommandApproval._();
    if (commandId != null) result.commandId = commandId;
    if (approved != null) result.approved = approved;
    return result;
  }

  CommandApproval._();

  factory CommandApproval.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      CommandApproval()..mergeFromBuffer(data, registry);
  factory CommandApproval.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      CommandApproval()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'CommandApproval',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: CommandApproval.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'commandId')
    ..aOB(2, _omitFieldNames ? '' : 'approved')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  CommandApproval clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  CommandApproval copyWith(void Function(CommandApproval) updates) =>
      super.copyWith((message) => updates(message as CommandApproval))
          as CommandApproval;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use CommandApproval() / CommandApproval.new instead')
  static CommandApproval create() => CommandApproval._();
  static $pb.GeneratedMessage $_createMessage() => CommandApproval._();
  @$core.override
  CommandApproval createEmptyInstance() => CommandApproval._();
  @$core.pragma('dart2js:noInline')
  static CommandApproval getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<CommandApproval>(
          CommandApproval.$_createMessage);
  static CommandApproval? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get commandId => $_getSZ(0);
  @$pb.TagNumber(1)
  set commandId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasCommandId() => $_has(0);
  @$pb.TagNumber(1)
  void clearCommandId() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.bool get approved => $_getBF(1);
  @$pb.TagNumber(2)
  set approved($core.bool value) => $_setBool(1, value);
  @$pb.TagNumber(2)
  $core.bool hasApproved() => $_has(1);
  @$pb.TagNumber(2)
  void clearApproved() => $_clearField(2);
}

class KeepAlive extends $pb.GeneratedMessage {
  factory KeepAlive({
    $fixnum.Int64? timestamp,
  }) {
    final result = KeepAlive._();
    if (timestamp != null) result.timestamp = timestamp;
    return result;
  }

  KeepAlive._();

  factory KeepAlive.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      KeepAlive()..mergeFromBuffer(data, registry);
  factory KeepAlive.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      KeepAlive()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'KeepAlive',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: KeepAlive.$_createMessage)
    ..aInt64(1, _omitFieldNames ? '' : 'timestamp')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  KeepAlive clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  KeepAlive copyWith(void Function(KeepAlive) updates) =>
      super.copyWith((message) => updates(message as KeepAlive)) as KeepAlive;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use KeepAlive() / KeepAlive.new instead')
  static KeepAlive create() => KeepAlive._();
  static $pb.GeneratedMessage $_createMessage() => KeepAlive._();
  @$core.override
  KeepAlive createEmptyInstance() => KeepAlive._();
  @$core.pragma('dart2js:noInline')
  static KeepAlive getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<KeepAlive>(KeepAlive.$_createMessage);
  static KeepAlive? _defaultInstance;

  @$pb.TagNumber(1)
  $fixnum.Int64 get timestamp => $_getI64(0);
  @$pb.TagNumber(1)
  set timestamp($fixnum.Int64 value) => $_setInt64(0, value);
  @$pb.TagNumber(1)
  $core.bool hasTimestamp() => $_has(0);
  @$pb.TagNumber(1)
  void clearTimestamp() => $_clearField(1);
}

enum CoreMessage_Content {
  thinking,
  toolRequest,
  commandRequest,
  response,
  error,
  iteration,
  planUpdate,
  notSet
}

/// Mensagens do Core para o Desktop
class CoreMessage extends $pb.GeneratedMessage {
  factory CoreMessage({
    $core.String? sessionId,
    AgentThinking? thinking,
    ToolRequest? toolRequest,
    CommandRequest? commandRequest,
    AgentResponse? response,
    ErrorMessage? error,
    IterationUpdate? iteration,
    PlanUpdate? planUpdate,
  }) {
    final result = CoreMessage._();
    if (sessionId != null) result.sessionId = sessionId;
    if (thinking != null) result.thinking = thinking;
    if (toolRequest != null) result.toolRequest = toolRequest;
    if (commandRequest != null) result.commandRequest = commandRequest;
    if (response != null) result.response = response;
    if (error != null) result.error = error;
    if (iteration != null) result.iteration = iteration;
    if (planUpdate != null) result.planUpdate = planUpdate;
    return result;
  }

  CoreMessage._();

  factory CoreMessage.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      CoreMessage()..mergeFromBuffer(data, registry);
  factory CoreMessage.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      CoreMessage()..mergeFromJson(json, registry);

  static const $core.Map<$core.int, CoreMessage_Content>
      _CoreMessage_ContentByTag = {
    2: CoreMessage_Content.thinking,
    3: CoreMessage_Content.toolRequest,
    4: CoreMessage_Content.commandRequest,
    5: CoreMessage_Content.response,
    6: CoreMessage_Content.error,
    7: CoreMessage_Content.iteration,
    8: CoreMessage_Content.planUpdate,
    0: CoreMessage_Content.notSet
  };
  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'CoreMessage',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: CoreMessage.$_createMessage)
    ..oo(0, [2, 3, 4, 5, 6, 7, 8])
    ..aOS(1, _omitFieldNames ? '' : 'sessionId')
    ..aOM<AgentThinking>(2, _omitFieldNames ? '' : 'thinking',
        subBuilder: AgentThinking.$_createMessage)
    ..aOM<ToolRequest>(3, _omitFieldNames ? '' : 'toolRequest',
        subBuilder: ToolRequest.$_createMessage)
    ..aOM<CommandRequest>(4, _omitFieldNames ? '' : 'commandRequest',
        subBuilder: CommandRequest.$_createMessage)
    ..aOM<AgentResponse>(5, _omitFieldNames ? '' : 'response',
        subBuilder: AgentResponse.$_createMessage)
    ..aOM<ErrorMessage>(6, _omitFieldNames ? '' : 'error',
        subBuilder: ErrorMessage.$_createMessage)
    ..aOM<IterationUpdate>(7, _omitFieldNames ? '' : 'iteration',
        subBuilder: IterationUpdate.$_createMessage)
    ..aOM<PlanUpdate>(8, _omitFieldNames ? '' : 'planUpdate',
        subBuilder: PlanUpdate.$_createMessage)
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  CoreMessage clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  CoreMessage copyWith(void Function(CoreMessage) updates) =>
      super.copyWith((message) => updates(message as CoreMessage))
          as CoreMessage;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use CoreMessage() / CoreMessage.new instead')
  static CoreMessage create() => CoreMessage._();
  static $pb.GeneratedMessage $_createMessage() => CoreMessage._();
  @$core.override
  CoreMessage createEmptyInstance() => CoreMessage._();
  @$core.pragma('dart2js:noInline')
  static CoreMessage getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<CoreMessage>(
          CoreMessage.$_createMessage);
  static CoreMessage? _defaultInstance;

  @$pb.TagNumber(2)
  @$pb.TagNumber(3)
  @$pb.TagNumber(4)
  @$pb.TagNumber(5)
  @$pb.TagNumber(6)
  @$pb.TagNumber(7)
  @$pb.TagNumber(8)
  CoreMessage_Content whichContent() =>
      _CoreMessage_ContentByTag[$_whichOneof(0)]!;
  @$pb.TagNumber(2)
  @$pb.TagNumber(3)
  @$pb.TagNumber(4)
  @$pb.TagNumber(5)
  @$pb.TagNumber(6)
  @$pb.TagNumber(7)
  @$pb.TagNumber(8)
  void clearContent() => $_clearField($_whichOneof(0));

  @$pb.TagNumber(1)
  $core.String get sessionId => $_getSZ(0);
  @$pb.TagNumber(1)
  set sessionId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasSessionId() => $_has(0);
  @$pb.TagNumber(1)
  void clearSessionId() => $_clearField(1);

  @$pb.TagNumber(2)
  AgentThinking get thinking => $_getN(1);
  @$pb.TagNumber(2)
  set thinking(AgentThinking value) => $_setField(2, value);
  @$pb.TagNumber(2)
  $core.bool hasThinking() => $_has(1);
  @$pb.TagNumber(2)
  void clearThinking() => $_clearField(2);
  @$pb.TagNumber(2)
  AgentThinking ensureThinking() => $_ensure(1);

  @$pb.TagNumber(3)
  ToolRequest get toolRequest => $_getN(2);
  @$pb.TagNumber(3)
  set toolRequest(ToolRequest value) => $_setField(3, value);
  @$pb.TagNumber(3)
  $core.bool hasToolRequest() => $_has(2);
  @$pb.TagNumber(3)
  void clearToolRequest() => $_clearField(3);
  @$pb.TagNumber(3)
  ToolRequest ensureToolRequest() => $_ensure(2);

  @$pb.TagNumber(4)
  CommandRequest get commandRequest => $_getN(3);
  @$pb.TagNumber(4)
  set commandRequest(CommandRequest value) => $_setField(4, value);
  @$pb.TagNumber(4)
  $core.bool hasCommandRequest() => $_has(3);
  @$pb.TagNumber(4)
  void clearCommandRequest() => $_clearField(4);
  @$pb.TagNumber(4)
  CommandRequest ensureCommandRequest() => $_ensure(3);

  @$pb.TagNumber(5)
  AgentResponse get response => $_getN(4);
  @$pb.TagNumber(5)
  set response(AgentResponse value) => $_setField(5, value);
  @$pb.TagNumber(5)
  $core.bool hasResponse() => $_has(4);
  @$pb.TagNumber(5)
  void clearResponse() => $_clearField(5);
  @$pb.TagNumber(5)
  AgentResponse ensureResponse() => $_ensure(4);

  @$pb.TagNumber(6)
  ErrorMessage get error => $_getN(5);
  @$pb.TagNumber(6)
  set error(ErrorMessage value) => $_setField(6, value);
  @$pb.TagNumber(6)
  $core.bool hasError() => $_has(5);
  @$pb.TagNumber(6)
  void clearError() => $_clearField(6);
  @$pb.TagNumber(6)
  ErrorMessage ensureError() => $_ensure(5);

  @$pb.TagNumber(7)
  IterationUpdate get iteration => $_getN(6);
  @$pb.TagNumber(7)
  set iteration(IterationUpdate value) => $_setField(7, value);
  @$pb.TagNumber(7)
  $core.bool hasIteration() => $_has(6);
  @$pb.TagNumber(7)
  void clearIteration() => $_clearField(7);
  @$pb.TagNumber(7)
  IterationUpdate ensureIteration() => $_ensure(6);

  @$pb.TagNumber(8)
  PlanUpdate get planUpdate => $_getN(7);
  @$pb.TagNumber(8)
  set planUpdate(PlanUpdate value) => $_setField(8, value);
  @$pb.TagNumber(8)
  $core.bool hasPlanUpdate() => $_has(7);
  @$pb.TagNumber(8)
  void clearPlanUpdate() => $_clearField(8);
  @$pb.TagNumber(8)
  PlanUpdate ensurePlanUpdate() => $_ensure(7);
}

class AgentThinking extends $pb.GeneratedMessage {
  factory AgentThinking({
    $core.String? message,
    $core.int? iteration,
    $core.String? toolName,
  }) {
    final result = AgentThinking._();
    if (message != null) result.message = message;
    if (iteration != null) result.iteration = iteration;
    if (toolName != null) result.toolName = toolName;
    return result;
  }

  AgentThinking._();

  factory AgentThinking.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      AgentThinking()..mergeFromBuffer(data, registry);
  factory AgentThinking.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      AgentThinking()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'AgentThinking',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: AgentThinking.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'message')
    ..aI(2, _omitFieldNames ? '' : 'iteration')
    ..aOS(3, _omitFieldNames ? '' : 'toolName')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  AgentThinking clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  AgentThinking copyWith(void Function(AgentThinking) updates) =>
      super.copyWith((message) => updates(message as AgentThinking))
          as AgentThinking;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use AgentThinking() / AgentThinking.new instead')
  static AgentThinking create() => AgentThinking._();
  static $pb.GeneratedMessage $_createMessage() => AgentThinking._();
  @$core.override
  AgentThinking createEmptyInstance() => AgentThinking._();
  @$core.pragma('dart2js:noInline')
  static AgentThinking getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<AgentThinking>(
          AgentThinking.$_createMessage);
  static AgentThinking? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get message => $_getSZ(0);
  @$pb.TagNumber(1)
  set message($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasMessage() => $_has(0);
  @$pb.TagNumber(1)
  void clearMessage() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.int get iteration => $_getIZ(1);
  @$pb.TagNumber(2)
  set iteration($core.int value) => $_setSignedInt32(1, value);
  @$pb.TagNumber(2)
  $core.bool hasIteration() => $_has(1);
  @$pb.TagNumber(2)
  void clearIteration() => $_clearField(2);

  /// Tool que esta linha de progresso anuncia (`email_inbox`, `neo_bash`…); vazio
  /// quando a linha não vem de uma tool (o texto do modelo, um "Continuando…").
  /// O desktop usa para saber QUEM está trabalhando sem casar a frase
  /// (docs/desktop-chat-tres-colunas-plan.md, F5). Campo novo: cliente antigo ignora.
  @$pb.TagNumber(3)
  $core.String get toolName => $_getSZ(2);
  @$pb.TagNumber(3)
  set toolName($core.String value) => $_setString(2, value);
  @$pb.TagNumber(3)
  $core.bool hasToolName() => $_has(2);
  @$pb.TagNumber(3)
  void clearToolName() => $_clearField(3);
}

class ToolRequest extends $pb.GeneratedMessage {
  factory ToolRequest({
    $core.String? toolCallId,
    $core.String? toolName,
    $core.String? arguments,
    $core.bool? requiresApproval,
  }) {
    final result = ToolRequest._();
    if (toolCallId != null) result.toolCallId = toolCallId;
    if (toolName != null) result.toolName = toolName;
    if (arguments != null) result.arguments = arguments;
    if (requiresApproval != null) result.requiresApproval = requiresApproval;
    return result;
  }

  ToolRequest._();

  factory ToolRequest.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      ToolRequest()..mergeFromBuffer(data, registry);
  factory ToolRequest.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      ToolRequest()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'ToolRequest',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: ToolRequest.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'toolCallId')
    ..aOS(2, _omitFieldNames ? '' : 'toolName')
    ..aOS(3, _omitFieldNames ? '' : 'arguments')
    ..aOB(4, _omitFieldNames ? '' : 'requiresApproval')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  ToolRequest clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  ToolRequest copyWith(void Function(ToolRequest) updates) =>
      super.copyWith((message) => updates(message as ToolRequest))
          as ToolRequest;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use ToolRequest() / ToolRequest.new instead')
  static ToolRequest create() => ToolRequest._();
  static $pb.GeneratedMessage $_createMessage() => ToolRequest._();
  @$core.override
  ToolRequest createEmptyInstance() => ToolRequest._();
  @$core.pragma('dart2js:noInline')
  static ToolRequest getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<ToolRequest>(
          ToolRequest.$_createMessage);
  static ToolRequest? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get toolCallId => $_getSZ(0);
  @$pb.TagNumber(1)
  set toolCallId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasToolCallId() => $_has(0);
  @$pb.TagNumber(1)
  void clearToolCallId() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get toolName => $_getSZ(1);
  @$pb.TagNumber(2)
  set toolName($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasToolName() => $_has(1);
  @$pb.TagNumber(2)
  void clearToolName() => $_clearField(2);

  @$pb.TagNumber(3)
  $core.String get arguments => $_getSZ(2);
  @$pb.TagNumber(3)
  set arguments($core.String value) => $_setString(2, value);
  @$pb.TagNumber(3)
  $core.bool hasArguments() => $_has(2);
  @$pb.TagNumber(3)
  void clearArguments() => $_clearField(3);

  @$pb.TagNumber(4)
  $core.bool get requiresApproval => $_getBF(3);
  @$pb.TagNumber(4)
  set requiresApproval($core.bool value) => $_setBool(3, value);
  @$pb.TagNumber(4)
  $core.bool hasRequiresApproval() => $_has(3);
  @$pb.TagNumber(4)
  void clearRequiresApproval() => $_clearField(4);
}

class CommandRequest extends $pb.GeneratedMessage {
  factory CommandRequest({
    $core.String? commandId,
    $core.String? command,
    $core.String? explanation,
    $core.bool? isBackground,
  }) {
    final result = CommandRequest._();
    if (commandId != null) result.commandId = commandId;
    if (command != null) result.command = command;
    if (explanation != null) result.explanation = explanation;
    if (isBackground != null) result.isBackground = isBackground;
    return result;
  }

  CommandRequest._();

  factory CommandRequest.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      CommandRequest()..mergeFromBuffer(data, registry);
  factory CommandRequest.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      CommandRequest()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'CommandRequest',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: CommandRequest.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'commandId')
    ..aOS(2, _omitFieldNames ? '' : 'command')
    ..aOS(3, _omitFieldNames ? '' : 'explanation')
    ..aOB(4, _omitFieldNames ? '' : 'isBackground')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  CommandRequest clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  CommandRequest copyWith(void Function(CommandRequest) updates) =>
      super.copyWith((message) => updates(message as CommandRequest))
          as CommandRequest;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use CommandRequest() / CommandRequest.new instead')
  static CommandRequest create() => CommandRequest._();
  static $pb.GeneratedMessage $_createMessage() => CommandRequest._();
  @$core.override
  CommandRequest createEmptyInstance() => CommandRequest._();
  @$core.pragma('dart2js:noInline')
  static CommandRequest getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<CommandRequest>(
          CommandRequest.$_createMessage);
  static CommandRequest? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get commandId => $_getSZ(0);
  @$pb.TagNumber(1)
  set commandId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasCommandId() => $_has(0);
  @$pb.TagNumber(1)
  void clearCommandId() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get command => $_getSZ(1);
  @$pb.TagNumber(2)
  set command($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasCommand() => $_has(1);
  @$pb.TagNumber(2)
  void clearCommand() => $_clearField(2);

  @$pb.TagNumber(3)
  $core.String get explanation => $_getSZ(2);
  @$pb.TagNumber(3)
  set explanation($core.String value) => $_setString(2, value);
  @$pb.TagNumber(3)
  $core.bool hasExplanation() => $_has(2);
  @$pb.TagNumber(3)
  void clearExplanation() => $_clearField(3);

  @$pb.TagNumber(4)
  $core.bool get isBackground => $_getBF(3);
  @$pb.TagNumber(4)
  set isBackground($core.bool value) => $_setBool(3, value);
  @$pb.TagNumber(4)
  $core.bool hasIsBackground() => $_has(3);
  @$pb.TagNumber(4)
  void clearIsBackground() => $_clearField(4);
}

class AgentResponse extends $pb.GeneratedMessage {
  factory AgentResponse({
    $core.String? message,
    $core.bool? isFinal,
    $core.int? totalIterations,
    VoiceSettings? voice,
    $core.Iterable<SpeechSegment>? segments,
    $core.Iterable<FileRef>? files,
    $core.Iterable<JobRef>? jobs,
  }) {
    final result = AgentResponse._();
    if (message != null) result.message = message;
    if (isFinal != null) result.isFinal = isFinal;
    if (totalIterations != null) result.totalIterations = totalIterations;
    if (voice != null) result.voice = voice;
    if (segments != null) result.segments.addAll(segments);
    if (files != null) result.files.addAll(files);
    if (jobs != null) result.jobs.addAll(jobs);
    return result;
  }

  AgentResponse._();

  factory AgentResponse.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      AgentResponse()..mergeFromBuffer(data, registry);
  factory AgentResponse.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      AgentResponse()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'AgentResponse',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: AgentResponse.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'message')
    ..aOB(2, _omitFieldNames ? '' : 'isFinal')
    ..aI(3, _omitFieldNames ? '' : 'totalIterations')
    ..aOM<VoiceSettings>(4, _omitFieldNames ? '' : 'voice',
        subBuilder: VoiceSettings.$_createMessage)
    ..pPM<SpeechSegment>(5, _omitFieldNames ? '' : 'segments',
        subBuilder: SpeechSegment.$_createMessage)
    ..pPM<FileRef>(6, _omitFieldNames ? '' : 'files',
        subBuilder: FileRef.$_createMessage)
    ..pPM<JobRef>(7, _omitFieldNames ? '' : 'jobs',
        subBuilder: JobRef.$_createMessage)
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  AgentResponse clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  AgentResponse copyWith(void Function(AgentResponse) updates) =>
      super.copyWith((message) => updates(message as AgentResponse))
          as AgentResponse;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use AgentResponse() / AgentResponse.new instead')
  static AgentResponse create() => AgentResponse._();
  static $pb.GeneratedMessage $_createMessage() => AgentResponse._();
  @$core.override
  AgentResponse createEmptyInstance() => AgentResponse._();
  @$core.pragma('dart2js:noInline')
  static AgentResponse getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<AgentResponse>(
          AgentResponse.$_createMessage);
  static AgentResponse? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get message => $_getSZ(0);
  @$pb.TagNumber(1)
  set message($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasMessage() => $_has(0);
  @$pb.TagNumber(1)
  void clearMessage() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.bool get isFinal => $_getBF(1);
  @$pb.TagNumber(2)
  set isFinal($core.bool value) => $_setBool(1, value);
  @$pb.TagNumber(2)
  $core.bool hasIsFinal() => $_has(1);
  @$pb.TagNumber(2)
  void clearIsFinal() => $_clearField(2);

  @$pb.TagNumber(3)
  $core.int get totalIterations => $_getIZ(2);
  @$pb.TagNumber(3)
  set totalIterations($core.int value) => $_setSignedInt32(2, value);
  @$pb.TagNumber(3)
  $core.bool hasTotalIterations() => $_has(2);
  @$pb.TagNumber(3)
  void clearTotalIterations() => $_clearField(3);

  @$pb.TagNumber(4)
  VoiceSettings get voice => $_getN(3);
  @$pb.TagNumber(4)
  set voice(VoiceSettings value) => $_setField(4, value);
  @$pb.TagNumber(4)
  $core.bool hasVoice() => $_has(3);
  @$pb.TagNumber(4)
  void clearVoice() => $_clearField(4);
  @$pb.TagNumber(4)
  VoiceSettings ensureVoice() => $_ensure(3);

  /// Multi-voice reply: ordered speech segments, each optionally with its own
  /// voice (voice imitation). When present, the renderer speaks each segment in
  /// order; a segment with an empty `voice` uses the reply-level `voice` above.
  /// `message` still carries the full concatenated text (display + back-compat).
  @$pb.TagNumber(5)
  $pb.PbList<SpeechSegment> get segments => $_getList(4);

  /// Arquivos que o Neo gerou/catalogou nesta resposta (ex: um .zip criado via
  /// a tool file_save) — mesmo campo que o REST/NDJSON (`files`) já expõe pro
  /// neo-panel. Baixável via GET /api/v1/files/{id}/download no neo-core
  /// (endpoint aberto, agnóstico de cliente). Vazio quando nenhum file_save
  /// rodou neste turno.
  @$pb.TagNumber(6)
  $pb.PbList<FileRef> get files => $_getList(5);

  /// Tarefas em segundo plano que ESTA resposta abriu (hoje: o Claude Code, por
  /// claude_task/claude_reply). O desktop ancora o processo no balão: a faixa
  /// some quando a tarefa acaba ou a conversa troca, e o botão no balão a acha de
  /// novo. O histórico (/desktop/session/{id}/history) traz o mesmo `jobs`.
  @$pb.TagNumber(7)
  $pb.PbList<JobRef> get jobs => $_getList(6);
}

/// Uma tarefa (agent_job) presa a uma resposta. `kind` é o do job (claude_code).
class JobRef extends $pb.GeneratedMessage {
  factory JobRef({
    $core.String? id,
    $core.String? kind,
  }) {
    final result = JobRef._();
    if (id != null) result.id = id;
    if (kind != null) result.kind = kind;
    return result;
  }

  JobRef._();

  factory JobRef.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      JobRef()..mergeFromBuffer(data, registry);
  factory JobRef.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      JobRef()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'JobRef',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: JobRef.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'id')
    ..aOS(2, _omitFieldNames ? '' : 'kind')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  JobRef clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  JobRef copyWith(void Function(JobRef) updates) =>
      super.copyWith((message) => updates(message as JobRef)) as JobRef;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use JobRef() / JobRef.new instead')
  static JobRef create() => JobRef._();
  static $pb.GeneratedMessage $_createMessage() => JobRef._();
  @$core.override
  JobRef createEmptyInstance() => JobRef._();
  @$core.pragma('dart2js:noInline')
  static JobRef getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<JobRef>(JobRef.$_createMessage);
  static JobRef? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get id => $_getSZ(0);
  @$pb.TagNumber(1)
  set id($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasId() => $_has(0);
  @$pb.TagNumber(1)
  void clearId() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get kind => $_getSZ(1);
  @$pb.TagNumber(2)
  set kind($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasKind() => $_has(1);
  @$pb.TagNumber(2)
  void clearKind() => $_clearField(2);
}

/// Referência a um arquivo gerado/catalogado (file_save), pronto pra download
/// via GET /api/v1/files/{id}/download no neo-core.
class FileRef extends $pb.GeneratedMessage {
  factory FileRef({
    $core.String? id,
    $core.String? name,
    $fixnum.Int64? sizeBytes,
  }) {
    final result = FileRef._();
    if (id != null) result.id = id;
    if (name != null) result.name = name;
    if (sizeBytes != null) result.sizeBytes = sizeBytes;
    return result;
  }

  FileRef._();

  factory FileRef.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      FileRef()..mergeFromBuffer(data, registry);
  factory FileRef.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      FileRef()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'FileRef',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: FileRef.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'id')
    ..aOS(2, _omitFieldNames ? '' : 'name')
    ..aInt64(3, _omitFieldNames ? '' : 'sizeBytes')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  FileRef clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  FileRef copyWith(void Function(FileRef) updates) =>
      super.copyWith((message) => updates(message as FileRef)) as FileRef;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use FileRef() / FileRef.new instead')
  static FileRef create() => FileRef._();
  static $pb.GeneratedMessage $_createMessage() => FileRef._();
  @$core.override
  FileRef createEmptyInstance() => FileRef._();
  @$core.pragma('dart2js:noInline')
  static FileRef getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<FileRef>(FileRef.$_createMessage);
  static FileRef? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get id => $_getSZ(0);
  @$pb.TagNumber(1)
  set id($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasId() => $_has(0);
  @$pb.TagNumber(1)
  void clearId() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get name => $_getSZ(1);
  @$pb.TagNumber(2)
  set name($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasName() => $_has(1);
  @$pb.TagNumber(2)
  void clearName() => $_clearField(2);

  @$pb.TagNumber(3)
  $fixnum.Int64 get sizeBytes => $_getI64(2);
  @$pb.TagNumber(3)
  set sizeBytes($fixnum.Int64 value) => $_setInt64(2, value);
  @$pb.TagNumber(3)
  $core.bool hasSizeBytes() => $_has(2);
  @$pb.TagNumber(3)
  void clearSizeBytes() => $_clearField(3);
}

/// One chunk of a multi-voice reply. `text` is spoken with `voice` if set,
/// otherwise with the AgentResponse-level default voice.
class SpeechSegment extends $pb.GeneratedMessage {
  factory SpeechSegment({
    $core.String? text,
    VoiceSettings? voice,
  }) {
    final result = SpeechSegment._();
    if (text != null) result.text = text;
    if (voice != null) result.voice = voice;
    return result;
  }

  SpeechSegment._();

  factory SpeechSegment.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      SpeechSegment()..mergeFromBuffer(data, registry);
  factory SpeechSegment.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      SpeechSegment()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'SpeechSegment',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: SpeechSegment.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'text')
    ..aOM<VoiceSettings>(2, _omitFieldNames ? '' : 'voice',
        subBuilder: VoiceSettings.$_createMessage)
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  SpeechSegment clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  SpeechSegment copyWith(void Function(SpeechSegment) updates) =>
      super.copyWith((message) => updates(message as SpeechSegment))
          as SpeechSegment;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use SpeechSegment() / SpeechSegment.new instead')
  static SpeechSegment create() => SpeechSegment._();
  static $pb.GeneratedMessage $_createMessage() => SpeechSegment._();
  @$core.override
  SpeechSegment createEmptyInstance() => SpeechSegment._();
  @$core.pragma('dart2js:noInline')
  static SpeechSegment getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<SpeechSegment>(
          SpeechSegment.$_createMessage);
  static SpeechSegment? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get text => $_getSZ(0);
  @$pb.TagNumber(1)
  set text($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasText() => $_has(0);
  @$pb.TagNumber(1)
  void clearText() => $_clearField(1);

  @$pb.TagNumber(2)
  VoiceSettings get voice => $_getN(1);
  @$pb.TagNumber(2)
  set voice(VoiceSettings value) => $_setField(2, value);
  @$pb.TagNumber(2)
  $core.bool hasVoice() => $_has(1);
  @$pb.TagNumber(2)
  void clearVoice() => $_clearField(2);
  @$pb.TagNumber(2)
  VoiceSettings ensureVoice() => $_ensure(1);
}

/// Active TTS voice the renderer (desktop) should use to speak the reply. Resolved
/// by neo-core from the persisted user preference (service="neo-voice").
class VoiceSettings extends $pb.GeneratedMessage {
  factory VoiceSettings({
    $core.String? engine,
    $core.String? voice,
    $core.String? language,
    $core.String? label,
  }) {
    final result = VoiceSettings._();
    if (engine != null) result.engine = engine;
    if (voice != null) result.voice = voice;
    if (language != null) result.language = language;
    if (label != null) result.label = label;
    return result;
  }

  VoiceSettings._();

  factory VoiceSettings.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      VoiceSettings()..mergeFromBuffer(data, registry);
  factory VoiceSettings.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      VoiceSettings()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'VoiceSettings',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: VoiceSettings.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'engine')
    ..aOS(2, _omitFieldNames ? '' : 'voice')
    ..aOS(3, _omitFieldNames ? '' : 'language')
    ..aOS(4, _omitFieldNames ? '' : 'label')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  VoiceSettings clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  VoiceSettings copyWith(void Function(VoiceSettings) updates) =>
      super.copyWith((message) => updates(message as VoiceSettings))
          as VoiceSettings;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use VoiceSettings() / VoiceSettings.new instead')
  static VoiceSettings create() => VoiceSettings._();
  static $pb.GeneratedMessage $_createMessage() => VoiceSettings._();
  @$core.override
  VoiceSettings createEmptyInstance() => VoiceSettings._();
  @$core.pragma('dart2js:noInline')
  static VoiceSettings getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<VoiceSettings>(
          VoiceSettings.$_createMessage);
  static VoiceSettings? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get engine => $_getSZ(0);
  @$pb.TagNumber(1)
  set engine($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasEngine() => $_has(0);
  @$pb.TagNumber(1)
  void clearEngine() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get voice => $_getSZ(1);
  @$pb.TagNumber(2)
  set voice($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasVoice() => $_has(1);
  @$pb.TagNumber(2)
  void clearVoice() => $_clearField(2);

  @$pb.TagNumber(3)
  $core.String get language => $_getSZ(2);
  @$pb.TagNumber(3)
  set language($core.String value) => $_setString(2, value);
  @$pb.TagNumber(3)
  $core.bool hasLanguage() => $_has(2);
  @$pb.TagNumber(3)
  void clearLanguage() => $_clearField(3);

  @$pb.TagNumber(4)
  $core.String get label => $_getSZ(3);
  @$pb.TagNumber(4)
  set label($core.String value) => $_setString(3, value);
  @$pb.TagNumber(4)
  $core.bool hasLabel() => $_has(3);
  @$pb.TagNumber(4)
  void clearLabel() => $_clearField(4);
}

class ErrorMessage extends $pb.GeneratedMessage {
  factory ErrorMessage({
    $core.String? error,
    $core.String? details,
  }) {
    final result = ErrorMessage._();
    if (error != null) result.error = error;
    if (details != null) result.details = details;
    return result;
  }

  ErrorMessage._();

  factory ErrorMessage.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      ErrorMessage()..mergeFromBuffer(data, registry);
  factory ErrorMessage.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      ErrorMessage()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'ErrorMessage',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: ErrorMessage.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'error')
    ..aOS(2, _omitFieldNames ? '' : 'details')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  ErrorMessage clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  ErrorMessage copyWith(void Function(ErrorMessage) updates) =>
      super.copyWith((message) => updates(message as ErrorMessage))
          as ErrorMessage;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use ErrorMessage() / ErrorMessage.new instead')
  static ErrorMessage create() => ErrorMessage._();
  static $pb.GeneratedMessage $_createMessage() => ErrorMessage._();
  @$core.override
  ErrorMessage createEmptyInstance() => ErrorMessage._();
  @$core.pragma('dart2js:noInline')
  static ErrorMessage getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<ErrorMessage>(
          ErrorMessage.$_createMessage);
  static ErrorMessage? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get error => $_getSZ(0);
  @$pb.TagNumber(1)
  set error($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasError() => $_has(0);
  @$pb.TagNumber(1)
  void clearError() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get details => $_getSZ(1);
  @$pb.TagNumber(2)
  set details($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasDetails() => $_has(1);
  @$pb.TagNumber(2)
  void clearDetails() => $_clearField(2);
}

class IterationUpdate extends $pb.GeneratedMessage {
  factory IterationUpdate({
    $core.int? current,
    $core.int? max,
  }) {
    final result = IterationUpdate._();
    if (current != null) result.current = current;
    if (max != null) result.max = max;
    return result;
  }

  IterationUpdate._();

  factory IterationUpdate.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      IterationUpdate()..mergeFromBuffer(data, registry);
  factory IterationUpdate.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      IterationUpdate()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'IterationUpdate',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: IterationUpdate.$_createMessage)
    ..aI(1, _omitFieldNames ? '' : 'current')
    ..aI(2, _omitFieldNames ? '' : 'max')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  IterationUpdate clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  IterationUpdate copyWith(void Function(IterationUpdate) updates) =>
      super.copyWith((message) => updates(message as IterationUpdate))
          as IterationUpdate;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use IterationUpdate() / IterationUpdate.new instead')
  static IterationUpdate create() => IterationUpdate._();
  static $pb.GeneratedMessage $_createMessage() => IterationUpdate._();
  @$core.override
  IterationUpdate createEmptyInstance() => IterationUpdate._();
  @$core.pragma('dart2js:noInline')
  static IterationUpdate getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<IterationUpdate>(
          IterationUpdate.$_createMessage);
  static IterationUpdate? _defaultInstance;

  @$pb.TagNumber(1)
  $core.int get current => $_getIZ(0);
  @$pb.TagNumber(1)
  set current($core.int value) => $_setSignedInt32(0, value);
  @$pb.TagNumber(1)
  $core.bool hasCurrent() => $_has(0);
  @$pb.TagNumber(1)
  void clearCurrent() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.int get max => $_getIZ(1);
  @$pb.TagNumber(2)
  set max($core.int value) => $_setSignedInt32(1, value);
  @$pb.TagNumber(2)
  $core.bool hasMax() => $_has(1);
  @$pb.TagNumber(2)
  void clearMax() => $_clearField(2);
}

class PlanUpdate extends $pb.GeneratedMessage {
  factory PlanUpdate({
    $core.String? planId,
    $core.String? goal,
    $core.Iterable<PlanStepInfo>? steps,
    $core.int? currentStep,
    $core.String? status,
    $core.String? parentPlanId,
  }) {
    final result = PlanUpdate._();
    if (planId != null) result.planId = planId;
    if (goal != null) result.goal = goal;
    if (steps != null) result.steps.addAll(steps);
    if (currentStep != null) result.currentStep = currentStep;
    if (status != null) result.status = status;
    if (parentPlanId != null) result.parentPlanId = parentPlanId;
    return result;
  }

  PlanUpdate._();

  factory PlanUpdate.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      PlanUpdate()..mergeFromBuffer(data, registry);
  factory PlanUpdate.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      PlanUpdate()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'PlanUpdate',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: PlanUpdate.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'planId')
    ..aOS(2, _omitFieldNames ? '' : 'goal')
    ..pPM<PlanStepInfo>(3, _omitFieldNames ? '' : 'steps',
        subBuilder: PlanStepInfo.$_createMessage)
    ..aI(4, _omitFieldNames ? '' : 'currentStep')
    ..aOS(5, _omitFieldNames ? '' : 'status')
    ..aOS(6, _omitFieldNames ? '' : 'parentPlanId')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  PlanUpdate clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  PlanUpdate copyWith(void Function(PlanUpdate) updates) =>
      super.copyWith((message) => updates(message as PlanUpdate)) as PlanUpdate;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use PlanUpdate() / PlanUpdate.new instead')
  static PlanUpdate create() => PlanUpdate._();
  static $pb.GeneratedMessage $_createMessage() => PlanUpdate._();
  @$core.override
  PlanUpdate createEmptyInstance() => PlanUpdate._();
  @$core.pragma('dart2js:noInline')
  static PlanUpdate getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<PlanUpdate>(PlanUpdate.$_createMessage);
  static PlanUpdate? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get planId => $_getSZ(0);
  @$pb.TagNumber(1)
  set planId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasPlanId() => $_has(0);
  @$pb.TagNumber(1)
  void clearPlanId() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get goal => $_getSZ(1);
  @$pb.TagNumber(2)
  set goal($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasGoal() => $_has(1);
  @$pb.TagNumber(2)
  void clearGoal() => $_clearField(2);

  @$pb.TagNumber(3)
  $pb.PbList<PlanStepInfo> get steps => $_getList(2);

  @$pb.TagNumber(4)
  $core.int get currentStep => $_getIZ(3);
  @$pb.TagNumber(4)
  set currentStep($core.int value) => $_setSignedInt32(3, value);
  @$pb.TagNumber(4)
  $core.bool hasCurrentStep() => $_has(3);
  @$pb.TagNumber(4)
  void clearCurrentStep() => $_clearField(4);

  @$pb.TagNumber(5)
  $core.String get status => $_getSZ(4);
  @$pb.TagNumber(5)
  set status($core.String value) => $_setString(4, value);
  @$pb.TagNumber(5)
  $core.bool hasStatus() => $_has(4);
  @$pb.TagNumber(5)
  void clearStatus() => $_clearField(5);

  @$pb.TagNumber(6)
  $core.String get parentPlanId => $_getSZ(5);
  @$pb.TagNumber(6)
  set parentPlanId($core.String value) => $_setString(5, value);
  @$pb.TagNumber(6)
  $core.bool hasParentPlanId() => $_has(5);
  @$pb.TagNumber(6)
  void clearParentPlanId() => $_clearField(6);
}

class PlanStepInfo extends $pb.GeneratedMessage {
  factory PlanStepInfo({
    $core.String? id,
    $core.int? index,
    $core.String? description,
    $core.String? toolName,
    $core.String? status,
    $core.String? resultSummary,
    $core.String? error,
  }) {
    final result = PlanStepInfo._();
    if (id != null) result.id = id;
    if (index != null) result.index = index;
    if (description != null) result.description = description;
    if (toolName != null) result.toolName = toolName;
    if (status != null) result.status = status;
    if (resultSummary != null) result.resultSummary = resultSummary;
    if (error != null) result.error = error;
    return result;
  }

  PlanStepInfo._();

  factory PlanStepInfo.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      PlanStepInfo()..mergeFromBuffer(data, registry);
  factory PlanStepInfo.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      PlanStepInfo()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'PlanStepInfo',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: PlanStepInfo.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'id')
    ..aI(2, _omitFieldNames ? '' : 'index')
    ..aOS(3, _omitFieldNames ? '' : 'description')
    ..aOS(4, _omitFieldNames ? '' : 'toolName')
    ..aOS(5, _omitFieldNames ? '' : 'status')
    ..aOS(6, _omitFieldNames ? '' : 'resultSummary')
    ..aOS(7, _omitFieldNames ? '' : 'error')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  PlanStepInfo clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  PlanStepInfo copyWith(void Function(PlanStepInfo) updates) =>
      super.copyWith((message) => updates(message as PlanStepInfo))
          as PlanStepInfo;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use PlanStepInfo() / PlanStepInfo.new instead')
  static PlanStepInfo create() => PlanStepInfo._();
  static $pb.GeneratedMessage $_createMessage() => PlanStepInfo._();
  @$core.override
  PlanStepInfo createEmptyInstance() => PlanStepInfo._();
  @$core.pragma('dart2js:noInline')
  static PlanStepInfo getDefault() =>
      _defaultInstance ??= $pb.GeneratedMessage.$_defaultFor<PlanStepInfo>(
          PlanStepInfo.$_createMessage);
  static PlanStepInfo? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get id => $_getSZ(0);
  @$pb.TagNumber(1)
  set id($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasId() => $_has(0);
  @$pb.TagNumber(1)
  void clearId() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.int get index => $_getIZ(1);
  @$pb.TagNumber(2)
  set index($core.int value) => $_setSignedInt32(1, value);
  @$pb.TagNumber(2)
  $core.bool hasIndex() => $_has(1);
  @$pb.TagNumber(2)
  void clearIndex() => $_clearField(2);

  @$pb.TagNumber(3)
  $core.String get description => $_getSZ(2);
  @$pb.TagNumber(3)
  set description($core.String value) => $_setString(2, value);
  @$pb.TagNumber(3)
  $core.bool hasDescription() => $_has(2);
  @$pb.TagNumber(3)
  void clearDescription() => $_clearField(3);

  @$pb.TagNumber(4)
  $core.String get toolName => $_getSZ(3);
  @$pb.TagNumber(4)
  set toolName($core.String value) => $_setString(3, value);
  @$pb.TagNumber(4)
  $core.bool hasToolName() => $_has(3);
  @$pb.TagNumber(4)
  void clearToolName() => $_clearField(4);

  @$pb.TagNumber(5)
  $core.String get status => $_getSZ(4);
  @$pb.TagNumber(5)
  set status($core.String value) => $_setString(4, value);
  @$pb.TagNumber(5)
  $core.bool hasStatus() => $_has(4);
  @$pb.TagNumber(5)
  void clearStatus() => $_clearField(5);

  @$pb.TagNumber(6)
  $core.String get resultSummary => $_getSZ(5);
  @$pb.TagNumber(6)
  set resultSummary($core.String value) => $_setString(5, value);
  @$pb.TagNumber(6)
  $core.bool hasResultSummary() => $_has(5);
  @$pb.TagNumber(6)
  void clearResultSummary() => $_clearField(6);

  @$pb.TagNumber(7)
  $core.String get error => $_getSZ(6);
  @$pb.TagNumber(7)
  set error($core.String value) => $_setString(6, value);
  @$pb.TagNumber(7)
  $core.bool hasError() => $_has(6);
  @$pb.TagNumber(7)
  void clearError() => $_clearField(7);
}

/// Health check
class HealthCheckRequest extends $pb.GeneratedMessage {
  factory HealthCheckRequest() => HealthCheckRequest._();

  HealthCheckRequest._();

  factory HealthCheckRequest.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      HealthCheckRequest()..mergeFromBuffer(data, registry);
  factory HealthCheckRequest.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      HealthCheckRequest()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'HealthCheckRequest',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: HealthCheckRequest.$_createMessage)
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  HealthCheckRequest clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  HealthCheckRequest copyWith(void Function(HealthCheckRequest) updates) =>
      super.copyWith((message) => updates(message as HealthCheckRequest))
          as HealthCheckRequest;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use HealthCheckRequest() / HealthCheckRequest.new instead')
  static HealthCheckRequest create() => HealthCheckRequest._();
  static $pb.GeneratedMessage $_createMessage() => HealthCheckRequest._();
  @$core.override
  HealthCheckRequest createEmptyInstance() => HealthCheckRequest._();
  @$core.pragma('dart2js:noInline')
  static HealthCheckRequest getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<HealthCheckRequest>(
          HealthCheckRequest.$_createMessage);
  static HealthCheckRequest? _defaultInstance;
}

class HealthCheckResponse extends $pb.GeneratedMessage {
  factory HealthCheckResponse({
    $core.bool? healthy,
    $core.String? version,
    $core.Iterable<$core.MapEntry<$core.String, $core.String>>? status,
  }) {
    final result = HealthCheckResponse._();
    if (healthy != null) result.healthy = healthy;
    if (version != null) result.version = version;
    if (status != null) result.status.addEntries(status);
    return result;
  }

  HealthCheckResponse._();

  factory HealthCheckResponse.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      HealthCheckResponse()..mergeFromBuffer(data, registry);
  factory HealthCheckResponse.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      HealthCheckResponse()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'HealthCheckResponse',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: HealthCheckResponse.$_createMessage)
    ..aOB(1, _omitFieldNames ? '' : 'healthy')
    ..aOS(2, _omitFieldNames ? '' : 'version')
    ..m<$core.String, $core.String>(3, _omitFieldNames ? '' : 'status',
        entryClassName: 'HealthCheckResponse.StatusEntry',
        keyFieldType: $pb.PbFieldType.OS,
        valueFieldType: $pb.PbFieldType.OS,
        packageName: const $pb.PackageName('neo.desktop'))
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  HealthCheckResponse clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  HealthCheckResponse copyWith(void Function(HealthCheckResponse) updates) =>
      super.copyWith((message) => updates(message as HealthCheckResponse))
          as HealthCheckResponse;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core
      .Deprecated('Use HealthCheckResponse() / HealthCheckResponse.new instead')
  static HealthCheckResponse create() => HealthCheckResponse._();
  static $pb.GeneratedMessage $_createMessage() => HealthCheckResponse._();
  @$core.override
  HealthCheckResponse createEmptyInstance() => HealthCheckResponse._();
  @$core.pragma('dart2js:noInline')
  static HealthCheckResponse getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<HealthCheckResponse>(
          HealthCheckResponse.$_createMessage);
  static HealthCheckResponse? _defaultInstance;

  @$pb.TagNumber(1)
  $core.bool get healthy => $_getBF(0);
  @$pb.TagNumber(1)
  set healthy($core.bool value) => $_setBool(0, value);
  @$pb.TagNumber(1)
  $core.bool hasHealthy() => $_has(0);
  @$pb.TagNumber(1)
  void clearHealthy() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get version => $_getSZ(1);
  @$pb.TagNumber(2)
  set version($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasVersion() => $_has(1);
  @$pb.TagNumber(2)
  void clearVersion() => $_clearField(2);

  @$pb.TagNumber(3)
  $pb.PbMap<$core.String, $core.String> get status => $_getMap(2);
}

/// Device info for connected devices list
class DeviceInfo extends $pb.GeneratedMessage {
  factory DeviceInfo({
    $core.String? deviceId,
    $core.String? deviceType,
    $core.String? model,
    $core.String? osPlatform,
    $core.String? osVersion,
    $core.String? clientVersion,
    $core.String? ipAddress,
    $fixnum.Int64? connectedAtUnix,
    $core.bool? isCurrentDevice,
    $core.bool? isOnline,
    $fixnum.Int64? lastHeartbeatUnix,
  }) {
    final result = DeviceInfo._();
    if (deviceId != null) result.deviceId = deviceId;
    if (deviceType != null) result.deviceType = deviceType;
    if (model != null) result.model = model;
    if (osPlatform != null) result.osPlatform = osPlatform;
    if (osVersion != null) result.osVersion = osVersion;
    if (clientVersion != null) result.clientVersion = clientVersion;
    if (ipAddress != null) result.ipAddress = ipAddress;
    if (connectedAtUnix != null) result.connectedAtUnix = connectedAtUnix;
    if (isCurrentDevice != null) result.isCurrentDevice = isCurrentDevice;
    if (isOnline != null) result.isOnline = isOnline;
    if (lastHeartbeatUnix != null) result.lastHeartbeatUnix = lastHeartbeatUnix;
    return result;
  }

  DeviceInfo._();

  factory DeviceInfo.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      DeviceInfo()..mergeFromBuffer(data, registry);
  factory DeviceInfo.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      DeviceInfo()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'DeviceInfo',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: DeviceInfo.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'deviceId')
    ..aOS(2, _omitFieldNames ? '' : 'deviceType')
    ..aOS(3, _omitFieldNames ? '' : 'model')
    ..aOS(4, _omitFieldNames ? '' : 'osPlatform')
    ..aOS(5, _omitFieldNames ? '' : 'osVersion')
    ..aOS(6, _omitFieldNames ? '' : 'clientVersion')
    ..aOS(7, _omitFieldNames ? '' : 'ipAddress')
    ..aInt64(8, _omitFieldNames ? '' : 'connectedAtUnix')
    ..aOB(9, _omitFieldNames ? '' : 'isCurrentDevice')
    ..aOB(10, _omitFieldNames ? '' : 'isOnline')
    ..aInt64(11, _omitFieldNames ? '' : 'lastHeartbeatUnix')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  DeviceInfo clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  DeviceInfo copyWith(void Function(DeviceInfo) updates) =>
      super.copyWith((message) => updates(message as DeviceInfo)) as DeviceInfo;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated('Use DeviceInfo() / DeviceInfo.new instead')
  static DeviceInfo create() => DeviceInfo._();
  static $pb.GeneratedMessage $_createMessage() => DeviceInfo._();
  @$core.override
  DeviceInfo createEmptyInstance() => DeviceInfo._();
  @$core.pragma('dart2js:noInline')
  static DeviceInfo getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<DeviceInfo>(DeviceInfo.$_createMessage);
  static DeviceInfo? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get deviceId => $_getSZ(0);
  @$pb.TagNumber(1)
  set deviceId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasDeviceId() => $_has(0);
  @$pb.TagNumber(1)
  void clearDeviceId() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get deviceType => $_getSZ(1);
  @$pb.TagNumber(2)
  set deviceType($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasDeviceType() => $_has(1);
  @$pb.TagNumber(2)
  void clearDeviceType() => $_clearField(2);

  @$pb.TagNumber(3)
  $core.String get model => $_getSZ(2);
  @$pb.TagNumber(3)
  set model($core.String value) => $_setString(2, value);
  @$pb.TagNumber(3)
  $core.bool hasModel() => $_has(2);
  @$pb.TagNumber(3)
  void clearModel() => $_clearField(3);

  @$pb.TagNumber(4)
  $core.String get osPlatform => $_getSZ(3);
  @$pb.TagNumber(4)
  set osPlatform($core.String value) => $_setString(3, value);
  @$pb.TagNumber(4)
  $core.bool hasOsPlatform() => $_has(3);
  @$pb.TagNumber(4)
  void clearOsPlatform() => $_clearField(4);

  @$pb.TagNumber(5)
  $core.String get osVersion => $_getSZ(4);
  @$pb.TagNumber(5)
  set osVersion($core.String value) => $_setString(4, value);
  @$pb.TagNumber(5)
  $core.bool hasOsVersion() => $_has(4);
  @$pb.TagNumber(5)
  void clearOsVersion() => $_clearField(5);

  @$pb.TagNumber(6)
  $core.String get clientVersion => $_getSZ(5);
  @$pb.TagNumber(6)
  set clientVersion($core.String value) => $_setString(5, value);
  @$pb.TagNumber(6)
  $core.bool hasClientVersion() => $_has(5);
  @$pb.TagNumber(6)
  void clearClientVersion() => $_clearField(6);

  @$pb.TagNumber(7)
  $core.String get ipAddress => $_getSZ(6);
  @$pb.TagNumber(7)
  set ipAddress($core.String value) => $_setString(6, value);
  @$pb.TagNumber(7)
  $core.bool hasIpAddress() => $_has(6);
  @$pb.TagNumber(7)
  void clearIpAddress() => $_clearField(7);

  @$pb.TagNumber(8)
  $fixnum.Int64 get connectedAtUnix => $_getI64(7);
  @$pb.TagNumber(8)
  set connectedAtUnix($fixnum.Int64 value) => $_setInt64(7, value);
  @$pb.TagNumber(8)
  $core.bool hasConnectedAtUnix() => $_has(7);
  @$pb.TagNumber(8)
  void clearConnectedAtUnix() => $_clearField(8);

  @$pb.TagNumber(9)
  $core.bool get isCurrentDevice => $_getBF(8);
  @$pb.TagNumber(9)
  set isCurrentDevice($core.bool value) => $_setBool(8, value);
  @$pb.TagNumber(9)
  $core.bool hasIsCurrentDevice() => $_has(8);
  @$pb.TagNumber(9)
  void clearIsCurrentDevice() => $_clearField(9);

  @$pb.TagNumber(10)
  $core.bool get isOnline => $_getBF(9);
  @$pb.TagNumber(10)
  set isOnline($core.bool value) => $_setBool(9, value);
  @$pb.TagNumber(10)
  $core.bool hasIsOnline() => $_has(9);
  @$pb.TagNumber(10)
  void clearIsOnline() => $_clearField(10);

  @$pb.TagNumber(11)
  $fixnum.Int64 get lastHeartbeatUnix => $_getI64(10);
  @$pb.TagNumber(11)
  set lastHeartbeatUnix($fixnum.Int64 value) => $_setInt64(10, value);
  @$pb.TagNumber(11)
  $core.bool hasLastHeartbeatUnix() => $_has(10);
  @$pb.TagNumber(11)
  void clearLastHeartbeatUnix() => $_clearField(11);
}

/// List connected devices request
class ListConnectedDevicesRequest extends $pb.GeneratedMessage {
  factory ListConnectedDevicesRequest({
    $core.String? userId,
  }) {
    final result = ListConnectedDevicesRequest._();
    if (userId != null) result.userId = userId;
    return result;
  }

  ListConnectedDevicesRequest._();

  factory ListConnectedDevicesRequest.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      ListConnectedDevicesRequest()..mergeFromBuffer(data, registry);
  factory ListConnectedDevicesRequest.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      ListConnectedDevicesRequest()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'ListConnectedDevicesRequest',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: ListConnectedDevicesRequest.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'userId')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  ListConnectedDevicesRequest clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  ListConnectedDevicesRequest copyWith(
          void Function(ListConnectedDevicesRequest) updates) =>
      super.copyWith(
              (message) => updates(message as ListConnectedDevicesRequest))
          as ListConnectedDevicesRequest;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated(
      'Use ListConnectedDevicesRequest() / ListConnectedDevicesRequest.new instead')
  static ListConnectedDevicesRequest create() =>
      ListConnectedDevicesRequest._();
  static $pb.GeneratedMessage $_createMessage() =>
      ListConnectedDevicesRequest._();
  @$core.override
  ListConnectedDevicesRequest createEmptyInstance() =>
      ListConnectedDevicesRequest._();
  @$core.pragma('dart2js:noInline')
  static ListConnectedDevicesRequest getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<ListConnectedDevicesRequest>(
          ListConnectedDevicesRequest.$_createMessage);
  static ListConnectedDevicesRequest? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get userId => $_getSZ(0);
  @$pb.TagNumber(1)
  set userId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasUserId() => $_has(0);
  @$pb.TagNumber(1)
  void clearUserId() => $_clearField(1);
}

class ListConnectedDevicesResponse extends $pb.GeneratedMessage {
  factory ListConnectedDevicesResponse({
    $core.Iterable<DeviceInfo>? devices,
  }) {
    final result = ListConnectedDevicesResponse._();
    if (devices != null) result.devices.addAll(devices);
    return result;
  }

  ListConnectedDevicesResponse._();

  factory ListConnectedDevicesResponse.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      ListConnectedDevicesResponse()..mergeFromBuffer(data, registry);
  factory ListConnectedDevicesResponse.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      ListConnectedDevicesResponse()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'ListConnectedDevicesResponse',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: ListConnectedDevicesResponse.$_createMessage)
    ..pPM<DeviceInfo>(1, _omitFieldNames ? '' : 'devices',
        subBuilder: DeviceInfo.$_createMessage)
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  ListConnectedDevicesResponse clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  ListConnectedDevicesResponse copyWith(
          void Function(ListConnectedDevicesResponse) updates) =>
      super.copyWith(
              (message) => updates(message as ListConnectedDevicesResponse))
          as ListConnectedDevicesResponse;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated(
      'Use ListConnectedDevicesResponse() / ListConnectedDevicesResponse.new instead')
  static ListConnectedDevicesResponse create() =>
      ListConnectedDevicesResponse._();
  static $pb.GeneratedMessage $_createMessage() =>
      ListConnectedDevicesResponse._();
  @$core.override
  ListConnectedDevicesResponse createEmptyInstance() =>
      ListConnectedDevicesResponse._();
  @$core.pragma('dart2js:noInline')
  static ListConnectedDevicesResponse getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<ListConnectedDevicesResponse>(
          ListConnectedDevicesResponse.$_createMessage);
  static ListConnectedDevicesResponse? _defaultInstance;

  @$pb.TagNumber(1)
  $pb.PbList<DeviceInfo> get devices => $_getList(0);
}

class RegisterDeviceRequest extends $pb.GeneratedMessage {
  factory RegisterDeviceRequest({
    $core.String? deviceId,
    $core.String? deviceType,
    $core.String? model,
    $core.String? osPlatform,
    $core.String? osVersion,
    $core.String? clientVersion,
    $core.String? ipAddress,
    $core.String? userId,
  }) {
    final result = RegisterDeviceRequest._();
    if (deviceId != null) result.deviceId = deviceId;
    if (deviceType != null) result.deviceType = deviceType;
    if (model != null) result.model = model;
    if (osPlatform != null) result.osPlatform = osPlatform;
    if (osVersion != null) result.osVersion = osVersion;
    if (clientVersion != null) result.clientVersion = clientVersion;
    if (ipAddress != null) result.ipAddress = ipAddress;
    if (userId != null) result.userId = userId;
    return result;
  }

  RegisterDeviceRequest._();

  factory RegisterDeviceRequest.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      RegisterDeviceRequest()..mergeFromBuffer(data, registry);
  factory RegisterDeviceRequest.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      RegisterDeviceRequest()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'RegisterDeviceRequest',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: RegisterDeviceRequest.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'deviceId')
    ..aOS(2, _omitFieldNames ? '' : 'deviceType')
    ..aOS(3, _omitFieldNames ? '' : 'model')
    ..aOS(4, _omitFieldNames ? '' : 'osPlatform')
    ..aOS(5, _omitFieldNames ? '' : 'osVersion')
    ..aOS(6, _omitFieldNames ? '' : 'clientVersion')
    ..aOS(7, _omitFieldNames ? '' : 'ipAddress')
    ..aOS(8, _omitFieldNames ? '' : 'userId')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  RegisterDeviceRequest clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  RegisterDeviceRequest copyWith(
          void Function(RegisterDeviceRequest) updates) =>
      super.copyWith((message) => updates(message as RegisterDeviceRequest))
          as RegisterDeviceRequest;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated(
      'Use RegisterDeviceRequest() / RegisterDeviceRequest.new instead')
  static RegisterDeviceRequest create() => RegisterDeviceRequest._();
  static $pb.GeneratedMessage $_createMessage() => RegisterDeviceRequest._();
  @$core.override
  RegisterDeviceRequest createEmptyInstance() => RegisterDeviceRequest._();
  @$core.pragma('dart2js:noInline')
  static RegisterDeviceRequest getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<RegisterDeviceRequest>(
          RegisterDeviceRequest.$_createMessage);
  static RegisterDeviceRequest? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get deviceId => $_getSZ(0);
  @$pb.TagNumber(1)
  set deviceId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasDeviceId() => $_has(0);
  @$pb.TagNumber(1)
  void clearDeviceId() => $_clearField(1);

  @$pb.TagNumber(2)
  $core.String get deviceType => $_getSZ(1);
  @$pb.TagNumber(2)
  set deviceType($core.String value) => $_setString(1, value);
  @$pb.TagNumber(2)
  $core.bool hasDeviceType() => $_has(1);
  @$pb.TagNumber(2)
  void clearDeviceType() => $_clearField(2);

  @$pb.TagNumber(3)
  $core.String get model => $_getSZ(2);
  @$pb.TagNumber(3)
  set model($core.String value) => $_setString(2, value);
  @$pb.TagNumber(3)
  $core.bool hasModel() => $_has(2);
  @$pb.TagNumber(3)
  void clearModel() => $_clearField(3);

  @$pb.TagNumber(4)
  $core.String get osPlatform => $_getSZ(3);
  @$pb.TagNumber(4)
  set osPlatform($core.String value) => $_setString(3, value);
  @$pb.TagNumber(4)
  $core.bool hasOsPlatform() => $_has(3);
  @$pb.TagNumber(4)
  void clearOsPlatform() => $_clearField(4);

  @$pb.TagNumber(5)
  $core.String get osVersion => $_getSZ(4);
  @$pb.TagNumber(5)
  set osVersion($core.String value) => $_setString(4, value);
  @$pb.TagNumber(5)
  $core.bool hasOsVersion() => $_has(4);
  @$pb.TagNumber(5)
  void clearOsVersion() => $_clearField(5);

  @$pb.TagNumber(6)
  $core.String get clientVersion => $_getSZ(5);
  @$pb.TagNumber(6)
  set clientVersion($core.String value) => $_setString(5, value);
  @$pb.TagNumber(6)
  $core.bool hasClientVersion() => $_has(5);
  @$pb.TagNumber(6)
  void clearClientVersion() => $_clearField(6);

  @$pb.TagNumber(7)
  $core.String get ipAddress => $_getSZ(6);
  @$pb.TagNumber(7)
  set ipAddress($core.String value) => $_setString(6, value);
  @$pb.TagNumber(7)
  $core.bool hasIpAddress() => $_has(6);
  @$pb.TagNumber(7)
  void clearIpAddress() => $_clearField(7);

  @$pb.TagNumber(8)
  $core.String get userId => $_getSZ(7);
  @$pb.TagNumber(8)
  set userId($core.String value) => $_setString(7, value);
  @$pb.TagNumber(8)
  $core.bool hasUserId() => $_has(7);
  @$pb.TagNumber(8)
  void clearUserId() => $_clearField(8);
}

class RegisterDeviceResponse extends $pb.GeneratedMessage {
  factory RegisterDeviceResponse({
    $core.bool? ok,
  }) {
    final result = RegisterDeviceResponse._();
    if (ok != null) result.ok = ok;
    return result;
  }

  RegisterDeviceResponse._();

  factory RegisterDeviceResponse.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      RegisterDeviceResponse()..mergeFromBuffer(data, registry);
  factory RegisterDeviceResponse.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      RegisterDeviceResponse()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'RegisterDeviceResponse',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: RegisterDeviceResponse.$_createMessage)
    ..aOB(1, _omitFieldNames ? '' : 'ok')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  RegisterDeviceResponse clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  RegisterDeviceResponse copyWith(
          void Function(RegisterDeviceResponse) updates) =>
      super.copyWith((message) => updates(message as RegisterDeviceResponse))
          as RegisterDeviceResponse;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated(
      'Use RegisterDeviceResponse() / RegisterDeviceResponse.new instead')
  static RegisterDeviceResponse create() => RegisterDeviceResponse._();
  static $pb.GeneratedMessage $_createMessage() => RegisterDeviceResponse._();
  @$core.override
  RegisterDeviceResponse createEmptyInstance() => RegisterDeviceResponse._();
  @$core.pragma('dart2js:noInline')
  static RegisterDeviceResponse getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<RegisterDeviceResponse>(
          RegisterDeviceResponse.$_createMessage);
  static RegisterDeviceResponse? _defaultInstance;

  @$pb.TagNumber(1)
  $core.bool get ok => $_getBF(0);
  @$pb.TagNumber(1)
  set ok($core.bool value) => $_setBool(0, value);
  @$pb.TagNumber(1)
  $core.bool hasOk() => $_has(0);
  @$pb.TagNumber(1)
  void clearOk() => $_clearField(1);
}

class UnregisterDeviceRequest extends $pb.GeneratedMessage {
  factory UnregisterDeviceRequest({
    $core.String? deviceId,
  }) {
    final result = UnregisterDeviceRequest._();
    if (deviceId != null) result.deviceId = deviceId;
    return result;
  }

  UnregisterDeviceRequest._();

  factory UnregisterDeviceRequest.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      UnregisterDeviceRequest()..mergeFromBuffer(data, registry);
  factory UnregisterDeviceRequest.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      UnregisterDeviceRequest()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'UnregisterDeviceRequest',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: UnregisterDeviceRequest.$_createMessage)
    ..aOS(1, _omitFieldNames ? '' : 'deviceId')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  UnregisterDeviceRequest clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  UnregisterDeviceRequest copyWith(
          void Function(UnregisterDeviceRequest) updates) =>
      super.copyWith((message) => updates(message as UnregisterDeviceRequest))
          as UnregisterDeviceRequest;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated(
      'Use UnregisterDeviceRequest() / UnregisterDeviceRequest.new instead')
  static UnregisterDeviceRequest create() => UnregisterDeviceRequest._();
  static $pb.GeneratedMessage $_createMessage() => UnregisterDeviceRequest._();
  @$core.override
  UnregisterDeviceRequest createEmptyInstance() => UnregisterDeviceRequest._();
  @$core.pragma('dart2js:noInline')
  static UnregisterDeviceRequest getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<UnregisterDeviceRequest>(
          UnregisterDeviceRequest.$_createMessage);
  static UnregisterDeviceRequest? _defaultInstance;

  @$pb.TagNumber(1)
  $core.String get deviceId => $_getSZ(0);
  @$pb.TagNumber(1)
  set deviceId($core.String value) => $_setString(0, value);
  @$pb.TagNumber(1)
  $core.bool hasDeviceId() => $_has(0);
  @$pb.TagNumber(1)
  void clearDeviceId() => $_clearField(1);
}

class UnregisterDeviceResponse extends $pb.GeneratedMessage {
  factory UnregisterDeviceResponse({
    $core.bool? ok,
  }) {
    final result = UnregisterDeviceResponse._();
    if (ok != null) result.ok = ok;
    return result;
  }

  UnregisterDeviceResponse._();

  factory UnregisterDeviceResponse.fromBuffer($core.List<$core.int> data,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      UnregisterDeviceResponse()..mergeFromBuffer(data, registry);
  factory UnregisterDeviceResponse.fromJson($core.String json,
          [$pb.ExtensionRegistry registry = $pb.ExtensionRegistry.EMPTY]) =>
      UnregisterDeviceResponse()..mergeFromJson(json, registry);

  static final $pb.BuilderInfo _i = $pb.BuilderInfo(
      _omitMessageNames ? '' : 'UnregisterDeviceResponse',
      package: const $pb.PackageName(_omitMessageNames ? '' : 'neo.desktop'),
      createEmptyInstance: UnregisterDeviceResponse.$_createMessage)
    ..aOB(1, _omitFieldNames ? '' : 'ok')
    ..hasRequiredFields = false;

  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  UnregisterDeviceResponse clone() => deepCopy();
  @$core.Deprecated('See https://github.com/google/protobuf.dart/issues/998.')
  UnregisterDeviceResponse copyWith(
          void Function(UnregisterDeviceResponse) updates) =>
      super.copyWith((message) => updates(message as UnregisterDeviceResponse))
          as UnregisterDeviceResponse;

  @$core.override
  $pb.BuilderInfo get info_ => _i;

  @$core.pragma('dart2js:noInline')
  @$core.Deprecated(
      'Use UnregisterDeviceResponse() / UnregisterDeviceResponse.new instead')
  static UnregisterDeviceResponse create() => UnregisterDeviceResponse._();
  static $pb.GeneratedMessage $_createMessage() => UnregisterDeviceResponse._();
  @$core.override
  UnregisterDeviceResponse createEmptyInstance() =>
      UnregisterDeviceResponse._();
  @$core.pragma('dart2js:noInline')
  static UnregisterDeviceResponse getDefault() => _defaultInstance ??=
      $pb.GeneratedMessage.$_defaultFor<UnregisterDeviceResponse>(
          UnregisterDeviceResponse.$_createMessage);
  static UnregisterDeviceResponse? _defaultInstance;

  @$pb.TagNumber(1)
  $core.bool get ok => $_getBF(0);
  @$pb.TagNumber(1)
  set ok($core.bool value) => $_setBool(0, value);
  @$pb.TagNumber(1)
  $core.bool hasOk() => $_has(0);
  @$pb.TagNumber(1)
  void clearOk() => $_clearField(1);
}

const $core.bool _omitFieldNames =
    $core.bool.fromEnvironment('protobuf.omit_field_names');
const $core.bool _omitMessageNames =
    $core.bool.fromEnvironment('protobuf.omit_message_names');
