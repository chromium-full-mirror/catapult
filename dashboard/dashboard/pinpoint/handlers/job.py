# Copyright 2016 The Chromium Authors. All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.

from __future__ import print_function
from __future__ import division
from __future__ import absolute_import

import json
import logging
import re
import uuid

from flask import make_response, request
import six
import six.moves.urllib.parse

from dashboard.api import api_auth
from dashboard.api import api_request_handler
from dashboard.common import cloud_metric
from dashboard.common import utils
from dashboard.models import anomaly
from dashboard.pinpoint.handlers import new as new_module
from dashboard.pinpoint.models import job as job_module
from dashboard.pinpoint.models import job_state, attempt
from dashboard.pinpoint.models.change import change, commit, commit_cache
from dashboard.pinpoint.models.change import repository as repository_module
from dashboard.pinpoint.models.quest import find_isolate, run_test, read_value
from google.protobuf.timestamp_pb2 import Timestamp

_CAS_HOST = 'cas-viewer.appspot.com'
SWARMING_URL = "https://chrome-swarming.appspot.com"

_ALLOWED_WRITEBACK_SERVICE_ACCOUNTS = frozenset({
    'pinpoint-worker@skia-infra-corp.iam.gserviceaccount.com',
    'pinpoint-worker@skia-infra-public.iam.gserviceaccount.com',
})
_STAGING_WRITEBACK_SERVICE_ACCOUNTS = (
    _ALLOWED_WRITEBACK_SERVICE_ACCOUNTS
    | frozenset({
        'pinpoint-worker@skia-infra-public-dev.iam.gserviceaccount.com',
    }))
_ALLOWED_COMPARISON_MODES = frozenset({
    job_state.FUNCTIONAL,
    job_state.PERFORMANCE,
})
_ALLOWED_WORKFLOW_HOSTS = frozenset({
    'temporal-ui.skia.org',
    'temporal-ui-dev.corp.goog',
    'skia-temporal-ui.corp.goog',
})
_GIT_HASH_RE = re.compile(r'\A[0-9a-fA-F]{40}\Z')
_CAS_DIGEST_RE = re.compile(r'\A([0-9a-fA-F]{64})/([0-9]+)\Z', re.ASCII)


def _AllowedWritebackServiceAccounts():
  if utils.IsStagingEnvironment():
    return _STAGING_WRITEBACK_SERVICE_ACCOUNTS
  return _ALLOWED_WRITEBACK_SERVICE_ACCOUNTS


def _CheckUser():
  if utils.IsDevAppserver():
    return
  api_auth.Authorize()
  email = (utils.GetEmail() or '').strip().lower()
  if email not in _AllowedWritebackServiceAccounts():
    logging.warning('Unauthorized caller for POST /api/job: %s', email)
    raise api_request_handler.ForbiddenError()


def _ValidateJobId(job_id):
  if not isinstance(job_id, six.string_types):
    raise ValueError('job_id must be a UUID string.')
  try:
    parsed = uuid.UUID(job_id)
  except (ValueError, AttributeError) as e:
    raise ValueError('job_id must be a valid UUID.') from e
  canonical = str(parsed)
  if canonical != job_id.lower():
    raise ValueError('job_id must be in canonical UUID format.')
  return canonical


def _ValidateGitHash(git_hash):
  if not isinstance(git_hash,
                    six.string_types) or not _GIT_HASH_RE.match(git_hash):
    raise ValueError('Commit git_hash must be a 40-character hex SHA-1.')
  return git_hash.lower()


def _ParseAllowedHttpsUrl(url, allowed_hosts):
  if not isinstance(url, six.string_types) or not url:
    raise ValueError('URL must be a non-empty string.')
  if any(ord(c) <= 0x20 or ord(c) >= 0x7f or c in '\\?#%;' for c in url):
    raise ValueError('Invalid characters in URL: %s' % url)
  parsed = six.moves.urllib.parse.urlsplit(url)
  host = parsed.hostname
  if (parsed.scheme != 'https' or not host or parsed.netloc.lower() != host
      or host not in allowed_hosts):
    raise ValueError('Disallowed URL host or scheme: %s' % url)
  if '//' in parsed.path:
    raise ValueError('Invalid URL path: %s' % url)
  segments = parsed.path.rstrip('/').split('/')[1:]
  if not segments or any(not seg or seg in ('.', '..') for seg in segments):
    raise ValueError('Invalid URL path: %s' % url)
  return parsed, segments


def _ValidateCasDigest(digest_value):
  if not isinstance(digest_value, six.string_types):
    raise ValueError('Invalid CAS digest value.')
  match = _CAS_DIGEST_RE.match(digest_value)
  if not match:
    raise ValueError('Invalid CAS digest: %s' % digest_value)
  return match.group(1).lower(), match.group(2)


def _ExtractCasInstance(cas_url):
  if cas_url is None or cas_url == '':
    return ''
  _, segments = _ParseAllowedHttpsUrl(cas_url, {_CAS_HOST})
  if 'blobs' not in segments:
    raise ValueError('Invalid CAS URL path: %s' % cas_url)
  blobs_index = segments.index('blobs')
  if blobs_index == 0:
    raise ValueError('Missing CAS instance in URL: %s' % cas_url)
  return '/'.join(segments[:blobs_index])


@cloud_metric.APIMetric("pinpoint", "/api/job")
def JobHandlerGet(job_id):
  try:
    job = job_module.JobFromId(job_id)
  except ValueError:
    return make_response(
        json.dumps({'error': 'Invalid job id: %s' % job_id}), 400)

  if not job:
    return make_response(
        json.dumps({'error': 'Unknown job id: %s' % job_id}), 404)

  opts = request.args.getlist('o')
  return make_response(json.dumps(job.AsDict(opts)))


@cloud_metric.APIMetric("pinpoint", "/api/job/gemini-analysis")
def GeminiAnalysisHandler(job_id):
  try:
    job = job_module.JobFromId(job_id)
  except ValueError:
    return make_response(
        json.dumps({'error': 'Invalid job id: %s' % job_id}), 400)

  if not job:
    return make_response(
        json.dumps({'error': 'Unknown job id: %s' % job_id}), 404)

  prompt_size_limit = request.args.get('limit')
  kwargs = {}
  if prompt_size_limit:
    try:
      kwargs['prompt_size_limit'] = int(prompt_size_limit)
    except ValueError:
      return make_response(
          json.dumps({'error': 'Invalid limit value: %s' % prompt_size_limit}),
          400)
  analysis = job.GetGeminiAnalysis(**kwargs)

  if analysis is None:
    return make_response(
        json.dumps({'error': 'Failed to generate analysis.'}), 500)

  return make_response(json.dumps({'analysis': analysis}))


def _WriteCommitCache(cache_entries):
  for (id_string, commit_url, author, created_time, subject,
       message) in cache_entries:
    commit_cache.Put(
        id_string,
        url=commit_url,
        author=author,
        created=created_time,
        subject=subject,
        message=message)


def _MarshalToChange(change_data):
  all_commits = []
  cache_entries = []
  for cm in change_data.get('commits', []):
    if not isinstance(cm, dict):
      raise ValueError('Commit entry must be a dict.')
    repo = cm.get('repository')
    if not isinstance(repo, six.string_types) or not repo:
      raise ValueError('Missing repository in commit.')
    normalized_repo = repository_module.NormalizeRepositoryUrl(repo)
    if not repository_module.IsAllowedRepositoryUrl(normalized_repo):
      raise ValueError('Repository URL is not allowed: %s' % repo)
    url_name = repository_module.RepositoryName(normalized_repo)
    gh = cm['gitHash'] if 'gitHash' in cm else cm.get('git_hash')
    gh = _ValidateGitHash(gh)
    commit_obj = commit.Commit(
        repository=url_name,
        git_hash=gh,
    )
    # this call ensures that self._repository_url is set from
    # repository datastore.
    repo_url = commit_obj.repository_url

    commit_url = cm.get('url')
    if commit_url is not None:
      if (not isinstance(commit_url, six.string_types)
          or not repository_module.IsAllowedRepositoryUrl(commit_url)):
        raise ValueError('Invalid commit url: %s' % commit_url)
      url_parts = commit_url.split('/+/')
      normalized_url_repo = repository_module.NormalizeRepositoryUrl(
          url_parts[0])
      if (len(url_parts) != 2 or url_parts[1].lower() != gh
          or normalized_url_repo not in (normalized_repo, repo_url)):
        raise ValueError('Invalid commit url: %s' % commit_url)
      commit_url = '%s/+/%s' % (normalized_url_repo, gh)
    else:
      commit_url = '%s/+/%s' % (repo_url, gh)

    created_arg = cm.get('created')
    if not isinstance(created_arg, dict):
      raise ValueError('Missing or invalid commit created timestamp.')
    created_time = Timestamp(
        seconds=created_arg.get('seconds'),
        nanos=created_arg.get('nanos')).ToDatetime()

    all_commits.append(commit_obj)
    cache_entries.append((
        commit_obj.id_string,
        commit_url,
        cm.get('author'),
        created_time,
        cm.get('subject'),
        cm.get('message'),
    ))

  return change.Change(commits=all_commits), cache_entries


def MarshalToChange(change_data):
  change_obj, cache_entries = _MarshalToChange(change_data)
  # Store validated commits after all commits in this change pass checks.
  _WriteCommitCache(cache_entries)
  return change_obj


def MarshalToAttempt(quests, change_data, legacy_attempt):
  all_executions = []

  def FindIsolateExecution(find_iso_exec):
    builder_details = find_iso_exec.get('details')[0]
    builder_name = builder_details.get('value')
    # TODO(b/322203189): Include buildbucket build ID in build info.
    iso_exec = find_isolate._FindIsolateExecution(None, builder_name, None,
                                                  None, None, None, None, None,
                                                  None)
    iso_details = find_iso_exec.get('details')[1]
    dig_url = iso_details.get('url', '')
    cas_instance = _ExtractCasInstance(dig_url)
    iso_value = iso_details.get('value', '')
    if iso_value is None or iso_value == '':
      isolate_hash = iso_value
    else:
      digest_hash, digest_size = _ValidateCasDigest(iso_value)
      if not cas_instance:
        raise ValueError('Missing CAS URL for build isolate digest.')
      isolate_hash = '%s/%s' % (digest_hash, digest_size)
    iso_exec._result_arguments = {
        # digest hash and bytes
        'isolate_hash': isolate_hash,
        # project, or casInstance
        'isolate_server': cas_instance,
    }
    iso_exec._completed = True
    return iso_exec

  def RunTestExecution(run_test_exec):
    bot_details = run_test_exec.get('details')[0]
    task_details = run_test_exec.get('details')[1]
    isolate_details = run_test_exec.get('details')[2]

    test_exec = run_test._RunTestExecution(None, SWARMING_URL, None, None, None,
                                           None, None, None, None)
    test_exec._bot_id = bot_details.get('value', '')
    test_exec._task_id = task_details.get('value', '')

    digest_value = isolate_details.get('value', '')
    digest_url = isolate_details.get('url', '')
    cas_instance = _ExtractCasInstance(digest_url)
    # when the swarming task errors, no isolate is returned.
    if digest_value is None or digest_value == '':
      logging.debug(
          'swarming task does not have cas output or incorrect output: %s',
          digest_value)
    else:
      digest_hash, digest_size = _ValidateCasDigest(digest_value)
      if not cas_instance:
        raise ValueError('Missing CAS URL for isolate digest.')
      test_exec._result_arguments = {
          'cas_root_ref': {
              'casInstance': cas_instance,
              'digest': {
                  'sizeBytes': digest_size,
                  'hash': digest_hash,
              }
          }
      }
    test_exec._completed = True
    return test_exec

  def ReadValueExec(result_values):
    value_exec = read_value.ReadValueExecution(None, None, None, None, None,
                                               None, None, None, None, None)
    value_exec._completed = True
    value_exec._result_values = tuple(result_values)
    return value_exec

  # idx 0 is always find_isolate execution
  executions = legacy_attempt.get('executions', [])
  all_executions.append(FindIsolateExecution(executions[0]))
  all_executions.append(RunTestExecution(executions[1]))
  # read value doesn't need anything from execution details and only requires
  # the results from the attempt.
  result_values = legacy_attempt.get('resultValues',
                                     legacy_attempt.get('result_values', []))
  all_executions.append(ReadValueExec(result_values))

  a = attempt.Attempt(quests, change_data)
  a._executions = all_executions
  return a


def MarshalToState(args):
  arguments = args.get('arguments', {})

  new_args = new_module._ArgumentsWithConfiguration(arguments)
  quests = new_module._GenerateQuests(new_args)
  all_changes = []
  all_attempts = {}  # map of change to attempts
  pending_cache_entries = []
  for s in args.get('state', []):
    # only map attempt if change is defined.
    if s.get('change'):
      change_data, cache_entries = _MarshalToChange(s.get('change'))
      all_changes.append(change_data)

      attempts_for_change = []
      for a in s.get('attempts', []):
        attempt_obj = MarshalToAttempt(quests, change_data, a)
        attempts_for_change.append(attempt_obj)
      all_attempts[change_data] = attempts_for_change
      pending_cache_entries.extend(cache_entries)

  js = job_state.JobState(
      quests=quests,
      comparison_mode=arguments.get('comparison_mode'),
      # only in arguments are they expected to be in string. elsewhere, they
      # need to be in int/float for calculations.
      # skia default is 1.0.
      comparison_magnitude=float(arguments.get('comparison_magnitude', 1.0)),
      # skia default is 10, but the pinpoint skia service will set to 20
      initial_attempt_count=int(arguments.get('initial_attempt_count', 20)),
  )
  direction_int = int(
      args.get('improvementDirection', args.get('improvement_direction', 4)))
  # see anomaly.py for mapping
  if direction_int == 0:
    js._improvement_direction = anomaly.UP
  elif direction_int == 1:
    js._improvement_direction = anomaly.DOWN
  else:
    js._improvement_direction = anomaly.UNKNOWN

  js._changes = all_changes
  js._attempts = all_attempts
  # Store validated commits after the full state passes validation.
  _WriteCommitCache(pending_cache_entries)
  return js


def MarshalArguments(arguments):
  # all arguments need to be in string:string format.
  ret = {}
  for k, v in arguments.items():
    ret[str(k)] = str(v)

  # some keys passed in are in camel case, but catapult expects them underscore
  # delimited.
  if ret.get('comparisonMagnitude'):
    ret['comparison_magnitude'] = ret.get('comparisonMagnitude')
    del ret['comparisonMagnitude']
  if ret.get('comparisonMode'):
    ret['comparison_mode'] = ret.get('comparisonMode')
    del ret['comparisonMode']
  if ret.get('startGitHash'):
    ret['start_git_hash'] = ret.get('startGitHash')
    del ret['startGitHash']
  if ret.get('endGitHash'):
    ret['end_git_hash'] = ret.get('endGitHash')
    del ret['endGitHash']
  if ret.get('initialAttemptCount'):
    ret['initial_attempt_count'] = ret.get('initialAttemptCount')
    del ret['initialAttemptCount']
  if ret.get('storyTags'):
    ret['story_tags'] = ret.get('storyTags')
    del ret['storyTags']

  return ret


def MarshalToJob(args):
  if not isinstance(args, dict):
    raise ValueError('Job payload must be a JSON object.')
  job_id_keys = [k for k in ('job_id', 'jobId', 'JobId') if k in args]
  if not job_id_keys:
    raise ValueError('Missing required job_id.')
  if len(job_id_keys) > 1:
    raise ValueError('Multiple job_id fields provided.')
  skia_job_id = _ValidateJobId(args[job_id_keys[0]])
  job = job_module.Job(id=skia_job_id)

  created_arg = args.get('created')
  if not isinstance(created_arg, dict):
    raise ValueError('Missing or invalid created timestamp.')
  created_timestamp = Timestamp(
      seconds=created_arg.get('seconds'),
      nanos=created_arg.get('nanos')).ToDatetime()
  updated_arg = args.get('updated')
  if not isinstance(updated_arg, dict):
    raise ValueError('Missing or invalid updated timestamp.')
  updated_timestamp = Timestamp(
      seconds=updated_arg.get('seconds'),
      nanos=updated_arg.get('nanos')).ToDatetime()

  raw_arguments = args.get('arguments')
  if raw_arguments is None:
    raw_arguments = {}
  if not isinstance(raw_arguments, dict):
    raise ValueError('arguments must be a dict.')
  arguments = MarshalArguments(raw_arguments)
  skia_workflow_url = args.get('skia_workflow_url', args.get('skiaWorkflowUrl'))
  if skia_workflow_url:
    arguments['skia_workflow_url'] = skia_workflow_url
  if arguments.get('skia_workflow_url'):
    parsed_wf, _ = _ParseAllowedHttpsUrl(arguments['skia_workflow_url'],
                                         _ALLOWED_WORKFLOW_HOSTS)
    arguments['skia_workflow_url'] = six.moves.urllib.parse.urlunsplit(
        (parsed_wf.scheme, parsed_wf.hostname, parsed_wf.path, '', ''))

  # Strict lowercase match is intentional (see new._ValidateComparisonMode).
  comparison_mode = arguments.get('comparison_mode')
  if comparison_mode not in _ALLOWED_COMPARISON_MODES:
    raise ValueError('Unsupported comparison_mode: %s' % comparison_mode)
  top_comparison_mode = args.get('comparison_mode', args.get('comparisonMode'))
  if (top_comparison_mode is not None
      and top_comparison_mode not in _ALLOWED_COMPARISON_MODES):
    raise ValueError('Unsupported comparison_mode: %s' % top_comparison_mode)

  stored_arguments = {
      k: v
      for k, v in arguments.items()
      if k not in new_module._CONFIGURATION_ONLY_ARGUMENTS
  }
  if not stored_arguments.get('configuration'):
    raise ValueError('Missing required configuration.')
  job.arguments = stored_arguments
  state_args = dict(args)
  state_args['arguments'] = stored_arguments

  job.project = args.get('project', 'chromium')
  job.comparison_mode = comparison_mode
  job.gerrit_server = None
  job.gerrit_change_id = None
  default_name = '[Skia] Performance bisect on {}/{}'.format(
      stored_arguments.get('configuration', ''),
      stored_arguments.get('benchmark', ''))
  job.name = args.get('name', str(default_name))
  job.tags = args.get('tags', {})
  job.user = args.get('user')

  job.created = created_timestamp
  job.started_time = created_timestamp
  job.updated = updated_timestamp
  job.started = args.get('completed', True)

  job.cancelled = False
  job.cancel_reason = None
  job.done = True
  job.task = None
  job.exception = None
  job.exception_details = None
  job.difference_count = args.get('differenceCount', 0)
  job.retry_count = 0

  benchmark_args = job_module.BenchmarkArguments()
  benchmark_args.benchmark = stored_arguments.get('benchmark')
  benchmark_args.story = stored_arguments.get('story')
  benchmark_args.story_tags = stored_arguments.get('story_tags')
  benchmark_args.chart = stored_arguments.get('chart')
  benchmark_args.statistic = stored_arguments.get('statistic')
  job.benchmark_arguments = benchmark_args

  job.use_execution_engine = False
  job.batch_id = None
  job.bots = args.get('bots', [])
  bug_id = args.get('bug_id')
  if bug_id:
    job.bug_id = int(bug_id)

  job.state = MarshalToState(state_args)
  k = job.put()

  return {
      'kind': k.kind(),
      'id': k.id(),
  }, job


@api_request_handler.RequestHandlerDecoratorFactory(_CheckUser)
@cloud_metric.APIMetric("pinpoint", "/api/job")
def JobHandlerPost():
  req_body = request.get_json(force=True)
  logging.info(json.dumps(req_body))
  if not req_body or not isinstance(req_body, dict):
    raise api_request_handler.BadRequestError('Body must be a JSON object')
  resp, _ = MarshalToJob(req_body)
  return resp
