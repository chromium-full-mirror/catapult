# Copyright 2020 The Chromium Authors. All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.

from __future__ import print_function
from __future__ import division
from __future__ import absolute_import

import copy
import datetime
import json
from unittest import mock

from dashboard.common import bot_configurations, namespaced_stored_object
from dashboard.pinpoint import test
from dashboard.pinpoint.handlers import job as job_handler
from dashboard.pinpoint.handlers import new as new_module
from dashboard.models import anomaly
from dashboard.pinpoint.models import job as job_module
from dashboard.pinpoint.models import results2 as results2_module
from dashboard.pinpoint.models.change import commit_cache

_CORP_WORKER_SA = 'pinpoint-worker@skia-infra-corp.iam.gserviceaccount.com'
_PUBLIC_WORKER_SA = 'pinpoint-worker@skia-infra-public.iam.gserviceaccount.com'
_DEV_WORKER_SA = (
    'pinpoint-worker@skia-infra-public-dev.iam.gserviceaccount.com')
_TEST_BOT_CONFIGS = {
    'win-10_laptop_low_end-perf': {
        'builder': 'foo',
        'target': 'bar',
        'bucket': 'luci.chrome.try',
        'swarming_server': 'https://chrome-swarming.appspot.com',
        'dimensions': [{
            'key': 'pool',
            'value': 'chrome.tests.pinpoint'
        }],
        'browser': 'somebrowser'
    },
}

TEST_ARGS = {
    'comparisonMode': 'performance',
    'target': 'performance_test_suite',
    'startGitHash': 'd9ac8dd553c566b8fe107dd8c8b2275c2c9c27f1',
    'endGitHash': '81a6a08061d9a2da7413021bce961d125dc40ca2',
    'initialAttemptCount': 20,
    'configuration': 'win-10_laptop_low_end-perf',
    'benchmark': 'blink_perf.owp_storage',
    'story': 'blob-perf-shm.html',
    'chart': 'blob-perf-shm',
    'comparisonMagnitude': 21.9925,
    'project': 'chromium'
}

TEST_CHANGE = {
    'commits': [{
        'gitHash': 'd9ac8dd553c566b8fe107dd8c8b2275c2c9c27f1',
        'repository': 'https://chromium.googlesource.com/chromium/src.git',
        'url': ('https://chromium.googlesource.com/chromium/src.git/+/'
                'd9ac8dd553c566b8fe107dd8c8b2275c2c9c27f1'),
        'author': ('chromium-internal-autoroll@skia-corp.google.com.iam.'
                   'gserviceaccount.com'),
        'created': {
            'seconds': 1715203672,
            'nanos': 523378460
        },
        'subject':
            ('Roll clank/internal/apps from aa5f21626312 to cf4e4bc14dfa '
             '(1 revision)'),
        'message':
            ('https://chrome-internal.googlesource.com/clank/internal/apps.'
             'git/+log/aa5f21626312..cf4e4bc14dfa\n\nIf this roll has '
             'caused a breakage, revert this CL and stop the roller\nusing '
             'the controls here:\nhttps://skia-autoroll.corp.goog/r/clank-'
             'apps-chromium-autoroll\nPlease CC chrome-brapp-engprod@google'
             '.com,haileywang@google.com on the revert to ensure that a '
             'human\nis aware of the problem.\n\nTo report a problem with '
             'the AutoRoller itself, please file a bug:\nhttps://issues.'
             'skia.org/issues/new?component=1389291&template=1850622\n\n'
             'Documentation for the AutoRoller is here:\nhttps://skia.'
             'googlesource.com/buildbot/+doc/main/autoroll/README.md\n\n'
             'Bug: None\nTbr: haileywang@google.com\nNo-Try: true\nChange-'
             'Id: Ia639005699512a1af35c52e898ac2d9b37d9f941\nReviewed-on: '
             'https://chromium-review.googlesource.com/c/chromium/src/+/'
             '5448433\nCommit-Queue: chromium-internal-autoroll <chromium-'
             'internal-autoroll@skia-corp.google.com.iam.gserviceaccount.'
             'com>\nBot-Commit: chromium-internal-autoroll <chromium-'
             'internal-autoroll@skia-corp.google.com.iam.gserviceaccount.'
             'com>\nCr-Commit-Position: refs/heads/main@{#1286049}\n'),
        'commitBranch': 'refs/heads/main',
        'commitPosition': 1286049,
        'reviewUrl':
            ('https://chromium-review.googlesource.com/c/chromium/src/+/'
             '5448433'),
        'changeId': 'Ia639005699512a1af35c52e898ac2d9b37d9f941'
    }]
}

TEST_ATTEMPT = {
    'executions': [{
        'completed':
            True,
        'exception':
            None,
        'details': [{
            'key': 'builder',
            'value': ''
        }, {
            'key':
                'isolate',
            'value':
                '',
            'url': ('https://cas-viewer.appspot.com/projects/chrome-swarming/'
                    'instances/default_instance/blobs/72b3779783071eb0ac3d730b'
                    '5b020bdcc7667cee0d036964c386a5721ea33fb0/183/tree')
        }]
    }, {
        'completed':
            True,
        'exception':
            None,
        'details': [{
            'key': 'bot',
            'value': 'win-80-e504',
            'url': 'https://chrome-swarming.appspot.com/bot?id=win-80-e504'
        }, {
            'key':
                'task',
            'value':
                '69341cde448cdc10',
            'url':
                'https://chrome-swarming.appspot.com/task?id=69341cde448cdc10'
        }, {
            'key':
                'isolate',
            'value': ('72b3779783071eb0ac3d730b5b020bdcc7667cee0d036964c386'
                      'a5721ea33fb0/183'),
            'url': ('https://cas-viewer.appspot.com/projects/chrome-swarming/'
                    'instances/default_instance/blobs/72b3779783071eb0ac3d730b'
                    '5b020bdcc7667cee0d036964c386a5721ea33fb0/183/tree')
        }]
    }, {
        'completed': True,
        'exception': None,
        'details': []
    }],
    'resultValues': [
        42, 40.200000000186265, 45.60000000009313, 57, 41, 38.60000000009313
    ]
}

TEST_JOB = {
    "jobId": "a692835d-c71e-4700-abd5-65a0d2c9a5f9",
    "configuration": "win-10_laptop_low_end-perf",
    "improvementDirection": 1,
    "arguments": TEST_ARGS,
    "project": "chromium",
    "comparisonMode": "performance",
    "name": "[Test Skia] Performance bisect test change",
    "user": "chromeperf@appspot.gserviceaccount.com",
    "created": {
        "seconds": 1715203672,
        "nanos": 523378460
    },
    "updated": {
        "seconds": 1715203672
    },
    "differenceCount": 2,
    "bots": [
        "win-78-e504",
        "win-80-e504",
        "win-96-e504",
    ],
    "metric": "blob-perf-shm",
    "quests": ["Build", "Test", "Get values"],
    "state": [{
        "change": TEST_CHANGE,
        "attempts": [TEST_ATTEMPT],
    }]
}


@mock.patch('dashboard.services.swarming.GetAliveBotsByDimensions',
            mock.MagicMock(return_value=["a"]))
@mock.patch('dashboard.common.cloud_metric._PublishTSCloudMetric',
            mock.MagicMock())
class JobTest(test.TestCase):

  @mock.patch.object(results2_module, 'GetCachedResults2', return_value="")
  def testGet_NotStarted(self, _):
    job = job_module.Job.New((), ())
    data = json.loads(self.testapp.get('/api/job/' + job.job_id).body)
    self.assertEqual(job.created.isoformat(), data['created'])

  @mock.patch.object(results2_module, 'GetCachedResults2', return_value="")
  def testGet_Started(self, _):
    job = job_module.Job.New((), ())
    job.started = True
    job.started_time = datetime.datetime.utcnow()
    job.put()

    data = json.loads(self.testapp.get('/api/job/' + job.job_id).body)
    self.assertEqual(job.started_time.isoformat(), data['started_time'])

  @mock.patch.object(job_handler.utils, 'IsDevAppserver', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'IsStagingEnvironment', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'GetEmail', return_value=_CORP_WORKER_SA)
  @mock.patch.object(job_handler.api_auth, 'Authorize', mock.MagicMock())
  def testPost_Success(self, *unused_args):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    response = self.testapp.post_json('/api/job', copy.deepcopy(TEST_JOB))
    self.assertEqual(response.status_int, 200)
    data = json.loads(response.body)
    self.assertEqual(data['kind'], 'Job')
    self.assertEqual(data['id'], TEST_JOB['jobId'])

  @mock.patch.object(job_handler.utils, 'IsDevAppserver', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'IsStagingEnvironment', return_value=False)
  @mock.patch.object(
      job_handler.utils,
      'GetEmail',
      return_value=' ' + _PUBLIC_WORKER_SA.upper())
  @mock.patch.object(job_handler.api_auth, 'Authorize', mock.MagicMock())
  def testPost_Success_PublicWorkerAndIdempotentRetry(self, *unused_args):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    payload = copy.deepcopy(TEST_JOB)
    del payload['jobId']
    payload['job_id'] = 'a692835d-c71e-4700-abd5-65a0d2c9a5f9'

    first = self.testapp.post_json('/api/job', payload)
    self.assertEqual(first.status_int, 200)
    self.assertEqual(json.loads(first.body)['id'], payload['job_id'])

    payload['name'] = '[Test Skia] Updated retry name'
    second = self.testapp.post_json('/api/job', payload)
    self.assertEqual(second.status_int, 200)
    self.assertEqual(json.loads(second.body)['id'], payload['job_id'])
    stored = job_module.JobFromId(payload['job_id'])
    self.assertEqual(stored.name, '[Test Skia] Updated retry name')

  @mock.patch.object(job_handler.utils, 'IsDevAppserver', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'IsStagingEnvironment', return_value=False)
  @mock.patch.object(job_handler.utils, 'IsTryjobUser', return_value=True)
  @mock.patch.object(
      job_handler.utils, 'GetEmail', return_value='user@chromium.org')
  @mock.patch.object(job_handler.api_auth, 'Authorize', mock.MagicMock())
  def testPost_Forbidden_RegularTryjobUser(self, *unused_args):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    response = self.testapp.post_json(
        '/api/job', copy.deepcopy(TEST_JOB), expect_errors=True)
    self.assertEqual(response.status_int, 403)

  @mock.patch.object(job_handler.utils, 'IsDevAppserver', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'IsStagingEnvironment', return_value=False)
  @mock.patch.object(job_handler.utils, 'GetEmail', return_value=_DEV_WORKER_SA)
  @mock.patch.object(job_handler.api_auth, 'Authorize', mock.MagicMock())
  def testPost_Forbidden_DevServiceAccountInProd(self, *unused_args):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    response = self.testapp.post_json(
        '/api/job', copy.deepcopy(TEST_JOB), expect_errors=True)
    self.assertEqual(response.status_int, 403)

  @mock.patch.object(job_handler.utils, 'IsDevAppserver', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'IsStagingEnvironment', return_value=True)
  @mock.patch.object(job_handler.utils, 'GetEmail', return_value=_DEV_WORKER_SA)
  @mock.patch.object(job_handler.api_auth, 'Authorize', mock.MagicMock())
  def testPost_Success_DevServiceAccountInStaging(self, *unused_args):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    response = self.testapp.post_json('/api/job', copy.deepcopy(TEST_JOB))
    self.assertEqual(response.status_int, 200)

  @mock.patch.object(job_handler.utils, 'IsDevAppserver', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'IsStagingEnvironment', return_value=False)
  @mock.patch.object(job_handler.utils, 'GetEmail', return_value=None)
  def testPost_Unauthenticated(self, *unused_args):
    response = self.testapp.post_json(
        '/api/job', copy.deepcopy(TEST_JOB), expect_errors=True)
    self.assertEqual(response.status_int, 401)

  @mock.patch.object(job_handler.utils, 'IsDevAppserver', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'IsStagingEnvironment', return_value=False)
  @mock.patch.object(job_handler.utils, 'GetEmail', return_value=None)
  @mock.patch.object(job_handler.api_auth, 'Authorize', mock.MagicMock())
  def testPost_Forbidden_EmptyEmail(self, *unused_args):
    response = self.testapp.post_json(
        '/api/job', copy.deepcopy(TEST_JOB), expect_errors=True)
    self.assertEqual(response.status_int, 403)

  @mock.patch.object(job_handler.utils, 'IsDevAppserver', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'IsStagingEnvironment', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'GetEmail', return_value=_CORP_WORKER_SA)
  @mock.patch.object(job_handler.api_auth, 'Authorize', mock.MagicMock())
  def testPost_EmptyBody(self, *unused_args):
    response = self.testapp.post_json('/api/job', {}, expect_errors=True)
    self.assertEqual(response.status_int, 400)

  @mock.patch.object(job_handler.utils, 'IsDevAppserver', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'IsStagingEnvironment', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'GetEmail', return_value=_CORP_WORKER_SA)
  @mock.patch.object(job_handler.api_auth, 'Authorize', mock.MagicMock())
  def testPost_NonDictBody(self, *unused_args):
    response = self.testapp.post_json(
        '/api/job', ['unexpected'], expect_errors=True)
    self.assertEqual(response.status_int, 400)

  @mock.patch.object(job_handler.utils, 'IsDevAppserver', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'IsStagingEnvironment', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'GetEmail', return_value=_CORP_WORKER_SA)
  @mock.patch.object(job_handler.api_auth, 'Authorize', mock.MagicMock())
  def testPost_InvalidJobId_IntegerRejectedAndExistingJobUntouched(
      self, *unused_args):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    existing = job_module.Job.New((), (), name='original-v1-job')
    payload = copy.deepcopy(TEST_JOB)
    del payload['jobId']
    payload['job_id'] = existing.key.id()

    response = self.testapp.post_json('/api/job', payload, expect_errors=True)
    self.assertEqual(response.status_int, 400)

    reloaded = job_module.JobFromId(existing.job_id)
    self.assertEqual(reloaded.name, 'original-v1-job')

  @mock.patch.object(job_handler.utils, 'IsDevAppserver', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'IsStagingEnvironment', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'GetEmail', return_value=_CORP_WORKER_SA)
  @mock.patch.object(job_handler.api_auth, 'Authorize', mock.MagicMock())
  def testPost_InvalidJobId_MissingOrNonUuidRejected(self, *unused_args):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    invalid_payloads = []

    missing = copy.deepcopy(TEST_JOB)
    del missing['jobId']
    invalid_payloads.append(missing)

    for bad_id in (
        '',
        None,
        0,
        123456,
        '15a0fb41090000',
        'not-a-uuid',
        'a692835dc71e4700abd565a0d2c9a5f9',
        '{a692835d-c71e-4700-abd5-65a0d2c9a5f9}',
        'urn:uuid:a692835d-c71e-4700-abd5-65a0d2c9a5f9',
    ):
      p = copy.deepcopy(TEST_JOB)
      del p['jobId']
      p['job_id'] = bad_id
      invalid_payloads.append(p)

    duplicate = copy.deepcopy(TEST_JOB)
    duplicate['job_id'] = 'a692835d-c71e-4700-abd5-65a0d2c9a5f9'
    invalid_payloads.append(duplicate)

    for payload in invalid_payloads:
      response = self.testapp.post_json('/api/job', payload, expect_errors=True)
      self.assertEqual(response.status_int, 400)

  @mock.patch.object(job_handler.utils, 'IsDevAppserver', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'IsStagingEnvironment', return_value=False)
  @mock.patch.object(
      job_handler.utils, 'GetEmail', return_value=_CORP_WORKER_SA)
  @mock.patch.object(job_handler.api_auth, 'Authorize', mock.MagicMock())
  def testPost_ComparisonModeTryOrInvalidRejected(self, *unused_args):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    for bad_mode in ('try', '', 'unknown', 'Performance'):
      payload = copy.deepcopy(TEST_JOB)
      payload['comparisonMode'] = bad_mode
      payload['arguments']['comparisonMode'] = bad_mode
      response = self.testapp.post_json('/api/job', payload, expect_errors=True)
      self.assertEqual(response.status_int, 400)

    missing_mode = copy.deepcopy(TEST_JOB)
    del missing_mode['comparisonMode']
    del missing_mode['arguments']['comparisonMode']
    response = self.testapp.post_json(
        '/api/job', missing_mode, expect_errors=True)
    self.assertEqual(response.status_int, 400)

    mismatched_top_mode = copy.deepcopy(TEST_JOB)
    mismatched_top_mode['comparisonMode'] = 'try'
    response = self.testapp.post_json(
        '/api/job', mismatched_top_mode, expect_errors=True)
    self.assertEqual(response.status_int, 400)


class MarshalObjectsTest(test.TestCase):

  def testMarshalArguments_SkiaResponse_AllStringValues(self):
    actual_args = job_handler.MarshalArguments(TEST_ARGS)
    # These are fields that are in camel case that should be replaced by
    # underscore delimited
    self.assertTrue('comparisonMagnitude' not in actual_args)
    self.assertEqual(
        str(TEST_ARGS['comparisonMagnitude']),
        actual_args['comparison_magnitude'])

    self.assertTrue('startGitHash' not in actual_args)
    self.assertEqual(TEST_ARGS['startGitHash'], actual_args['start_git_hash'])

    self.assertTrue('initialAttemptCount' not in actual_args)
    self.assertEqual(
        str(TEST_ARGS['initialAttemptCount']),
        actual_args['initial_attempt_count'])

  def testMarshalChange_ChromiumCommit_CommitObject(self):
    actual_change = job_handler.MarshalToChange(TEST_CHANGE)
    self.assertEqual(len(actual_change.commits), 1)
    actual_commit = actual_change.commits[0]

    self.assertEqual(actual_commit.repository, 'chromium')
    self.assertEqual(actual_commit.git_hash,
                     'd9ac8dd553c566b8fe107dd8c8b2275c2c9c27f1')

  def testMarshalAttempt_HappyPath_AttemptObject(self):
    namespaced_stored_object.Set(
        bot_configurations.BOT_CONFIGURATIONS_KEY, {
            'win-10_laptop_low_end-perf': {
                'builder': 'foo',
                'target': 'bar',
                'bucket': 'luci.chrome.try',
                'swarming_server': 'https://chrome-swarming.appspot.com',
                'dimensions': [{
                    'key': 'pool',
                    'value': 'chrome.tests.pinpoint'
                }],
                'browser': 'somebrowser'
            },
        })

    test_args = job_handler.MarshalArguments(TEST_ARGS)
    new_args = new_module._ArgumentsWithConfiguration(test_args)
    quests = new_module._GenerateQuests(new_args)

    change_data = job_handler.MarshalToChange(TEST_CHANGE)

    actual_attempt = job_handler.MarshalToAttempt(quests, change_data,
                                                  TEST_ATTEMPT)

    self.assertEqual(tuple(quests), actual_attempt.quests)
    self.assertEqual(len(actual_attempt.executions), 3)

    run_test_exec = TEST_ATTEMPT['executions'][1]
    actual_run_test_exec = actual_attempt.executions[1]
    self.assertEqual(run_test_exec['details'][0]['value'],
                     actual_run_test_exec.bot_id)
    self.assertEqual(run_test_exec['details'][1]['value'],
                     actual_run_test_exec._task_id)
    actual_cas_ref = actual_run_test_exec._result_arguments['cas_root_ref']
    self.assertEqual(('72b3779783071eb0ac3d730b5b020bdcc7667cee0d036964c386a57'
                      '21ea33fb0'), actual_cas_ref['digest']['hash'])
    self.assertEqual('183', actual_cas_ref['digest']['sizeBytes'])
    self.assertEqual('projects/chrome-swarming/instances/default_instance',
                     actual_cas_ref['casInstance'])

  def testMarshalToJob_HappyPath_JobObject(self):
    namespaced_stored_object.Set(
        bot_configurations.BOT_CONFIGURATIONS_KEY, {
            'win-10_laptop_low_end-perf': {
                'builder': 'foo',
                'target': 'bar',
                'bucket': 'luci.chrome.try',
                'swarming_server': 'https://chrome-swarming.appspot.com',
                'dimensions': [{
                    'key': 'pool',
                    'value': 'chrome.tests.pinpoint'
                }],
                'browser': 'somebrowser'
            },
        })

    # This includes using the provided arguments to create a job state object,
    # which in turn creates attempts and changes.
    _, actual_job = job_handler.MarshalToJob(copy.deepcopy(TEST_JOB))
    self.assertEqual(2, actual_job.difference_count)
    self.assertEqual('blink_perf.owp_storage',
                     actual_job.benchmark_arguments.benchmark)
    self.assertEqual(3, len(actual_job.bots))

    # Job state
    actual_state = actual_job.state
    self.assertEqual(3, len(actual_state._quests))
    self.assertEqual(20, actual_state.attempt_count)
    self.assertEqual(anomaly.DOWN, actual_state._improvement_direction)

  def testMarshalChange_DisallowedRepoUrlRejected(self):
    for bad_url in (
        '',
        None,
        'chromium',
        'http://chromium.googlesource.com/chromium/src.git',
        'https://example.com/chromium/src.git',
        'https://user@chromium.googlesource.com/chromium/src.git',
        'https://chromium.googlesource.com:443/chromium/src.git',
        'https://chromium.googlesource.com/chromium/../src.git',
        'https://chromium.googlesource.com/chromium/src?foo=bar',
    ):
      bad_change = copy.deepcopy(TEST_CHANGE)
      bad_change['commits'][0]['repository'] = bad_url
      with self.assertRaises(ValueError):
        job_handler.MarshalToChange(bad_change)
    with self.assertRaises(KeyError):
      commit_cache.Get('chromium@d9ac8dd553c566b8fe107dd8c8b2275c2c9c27f1')

  def testMarshalChange_InvalidGitHashRejected(self):
    for bad_hash in (
        None,
        '',
        12345,
        'HEAD',
        'short123',
        'z' * 40,
        'd9ac8dd553c566b8fe107dd8c8b2275c2c9c27f1\n',
        '../' + 'a' * 37,
    ):
      bad_change = copy.deepcopy(TEST_CHANGE)
      bad_change['commits'][0]['gitHash'] = bad_hash
      with self.assertRaises(ValueError):
        job_handler.MarshalToChange(bad_change)

  def testMarshalChange_InvalidCommitUrlRejected(self):
    valid_hash = 'd9ac8dd553c566b8fe107dd8c8b2275c2c9c27f1'
    other_hash = '81a6a08061d9a2da7413021bce961d125dc40ca2'
    for bad_url in (
        'https://example.com/chromium/src/+/' + valid_hash,
        'http://chromium.googlesource.com/chromium/src/+/' + valid_hash,
        'https://chromium.googlesource.com/chromium/src/+/' + other_hash,
        'https://chromium.googlesource.com/v8/v8/+/' + valid_hash,
        12345,
    ):
      bad_change = copy.deepcopy(TEST_CHANGE)
      bad_change['commits'][0]['url'] = bad_url
      with self.assertRaises(ValueError):
        job_handler.MarshalToChange(bad_change)

  def testMarshalChange_MissingUrlDefaultsToCanonical(self):
    change_data = copy.deepcopy(TEST_CHANGE)
    del change_data['commits'][0]['url']
    actual_change = job_handler.MarshalToChange(change_data)
    cached = commit_cache.Get(actual_change.commits[0].id_string)
    self.assertEqual(
        cached['url'], 'https://chromium.googlesource.com/chromium/src/+/'
        'd9ac8dd553c566b8fe107dd8c8b2275c2c9c27f1')

  def testMarshalChange_InvalidSecondCommitDoesNotCacheFirst(self):
    change_data = copy.deepcopy(TEST_CHANGE)
    second = copy.deepcopy(TEST_CHANGE['commits'][0])
    second['gitHash'] = 'not-a-valid-hash'
    change_data['commits'].append(second)
    with self.assertRaises(ValueError):
      job_handler.MarshalToChange(change_data)
    with self.assertRaises(KeyError):
      commit_cache.Get('chromium@d9ac8dd553c566b8fe107dd8c8b2275c2c9c27f1')

  def testMarshalChange_UnregisteredSrcRepoRejectedAndNotCached(self):
    valid_hash = 'd9ac8dd553c566b8fe107dd8c8b2275c2c9c27f1'
    change_data = copy.deepcopy(TEST_CHANGE)
    change_data['commits'][0]['repository'] = (
        'https://other.googlesource.com/foo/src')
    change_data['commits'][0]['url'] = (
        'https://other.googlesource.com/foo/src/+/' + valid_hash)
    with self.assertRaises(KeyError):
      job_handler.MarshalToChange(change_data)
    with self.assertRaises(KeyError):
      commit_cache.Get('chromium@' + valid_hash)

  def testMarshalToState_InvalidSecondStateDoesNotCacheFirst(self):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    first_hash = 'd9ac8dd553c566b8fe107dd8c8b2275c2c9c27f1'
    second_hash = '81a6a08061d9a2da7413021bce961d125dc40ca2'
    second_change = copy.deepcopy(TEST_CHANGE)
    second_change['commits'][0]['gitHash'] = second_hash
    second_change['commits'][0]['url'] = (
        'https://chromium.googlesource.com/chromium/src/+/' + second_hash)

    base_state_args = copy.deepcopy(TEST_JOB)
    base_state_args['arguments'] = job_handler.MarshalArguments(TEST_ARGS)

    bad_commit_state = copy.deepcopy(base_state_args)
    invalid_change = copy.deepcopy(second_change)
    invalid_change['commits'][0]['gitHash'] = 'not-a-valid-hash'
    bad_commit_state['state'].append({
        'change': invalid_change,
        'attempts': [copy.deepcopy(TEST_ATTEMPT)],
    })
    with self.assertRaises(ValueError):
      job_handler.MarshalToState(bad_commit_state)
    with self.assertRaises(KeyError):
      commit_cache.Get('chromium@' + first_hash)

    bad_attempt_state = copy.deepcopy(base_state_args)
    invalid_attempt = copy.deepcopy(TEST_ATTEMPT)
    invalid_attempt['executions'][1]['details'][2]['value'] = 'bad-digest'
    bad_attempt_state['state'].append({
        'change': copy.deepcopy(second_change),
        'attempts': [invalid_attempt],
    })
    with self.assertRaises(ValueError):
      job_handler.MarshalToState(bad_attempt_state)
    with self.assertRaises(KeyError):
      commit_cache.Get('chromium@' + first_hash)
    with self.assertRaises(KeyError):
      commit_cache.Get('chromium@' + second_hash)

    valid_state = copy.deepcopy(base_state_args)
    valid_state['state'].append({
        'change': copy.deepcopy(second_change),
        'attempts': [copy.deepcopy(TEST_ATTEMPT)],
    })
    job_handler.MarshalToState(valid_state)
    self.assertEqual(
        commit_cache.Get('chromium@' + first_hash)['url'],
        'https://chromium.googlesource.com/chromium/src/+/' + first_hash)
    self.assertEqual(
        commit_cache.Get('chromium@' + second_hash)['url'],
        'https://chromium.googlesource.com/chromium/src/+/' + second_hash)

  def testMarshalToJob_SnakeCaseJobIdCanonicalizedAndFunctionalAllowed(self):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    payload = copy.deepcopy(TEST_JOB)
    del payload['jobId']
    payload['job_id'] = 'A692835D-C71E-4700-ABD5-65A0D2C9A5F9'
    payload['comparisonMode'] = 'functional'
    payload['arguments']['comparisonMode'] = 'functional'

    resp, actual_job = job_handler.MarshalToJob(payload)
    self.assertEqual(resp['id'], 'a692835d-c71e-4700-abd5-65a0d2c9a5f9')
    self.assertEqual(actual_job.job_id, 'a692835d-c71e-4700-abd5-65a0d2c9a5f9')
    self.assertEqual(actual_job.comparison_mode, 'functional')

  @mock.patch('dashboard.services.swarming.GetAliveBotsByDimensions',
              mock.MagicMock(return_value=['a']))
  def testMarshalToJob_IntegerJobIdRejectedAndExistingUntouched(self):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    existing = job_module.Job.New((), (), name='original-v1-job')
    payload = copy.deepcopy(TEST_JOB)
    del payload['jobId']
    payload['job_id'] = existing.key.id()
    with self.assertRaises(ValueError):
      job_handler.MarshalToJob(payload)
    reloaded = job_module.JobFromId(existing.job_id)
    self.assertEqual(reloaded.name, 'original-v1-job')

  def testMarshalToJob_ComparisonModeTryRejected(self):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    payload = copy.deepcopy(TEST_JOB)
    payload['comparisonMode'] = 'try'
    payload['arguments']['comparisonMode'] = 'try'
    with self.assertRaises(ValueError):
      job_handler.MarshalToJob(payload)

  def testMarshalToJob_StripsConfigurationOnlyArguments(self):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    payload = copy.deepcopy(TEST_JOB)
    payload['arguments'].update({
        'swarming_server': 'https://example.com',
        'dimensions': '[{"key": "pool", "value": "other"}]',
        'cipd_input': '{"packages": []}',
        'caches': '[]',
        'command': '["echo"]',
        'relative_cwd': 'out/Other',
        'bucket': 'luci.chrome.ci',
        'builder': 'other-builder',
    })
    _, actual_job = job_handler.MarshalToJob(payload)
    for field in new_module._CONFIGURATION_ONLY_ARGUMENTS:
      self.assertNotIn(field, actual_job.arguments)

  def testMarshalToJob_SkiaWorkflowUrlValidation(self):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    valid_url = (
        'https://temporal-ui.skia.org/namespaces/perf-internal/workflows/'
        'a692835d-c71e-4700-abd5-65a0d2c9a5f9')
    payload = copy.deepcopy(TEST_JOB)
    payload['skia_workflow_url'] = valid_url
    _, actual_job = job_handler.MarshalToJob(payload)
    self.assertEqual(actual_job.arguments['skia_workflow_url'], valid_url)

    wf_path = '/namespaces/perf-internal/workflows/abc'
    for bad_url in (
        'http://temporal-ui.skia.org' + wf_path,
        'https://example.com' + wf_path,
        'https://user@temporal-ui.skia.org' + wf_path,
        'https://temporal-ui.skia.org:8443' + wf_path,
        'https://temporal-ui.skia.org/namespaces/../workflows/abc',
        'https://temporal-ui.skia.org' + wf_path + '?x=1',
    ):
      bad_payload = copy.deepcopy(TEST_JOB)
      bad_payload['skia_workflow_url'] = bad_url
      with self.assertRaises(ValueError):
        job_handler.MarshalToJob(bad_payload)

      bad_arg_payload = copy.deepcopy(TEST_JOB)
      bad_arg_payload['arguments']['skia_workflow_url'] = bad_url
      with self.assertRaises(ValueError):
        job_handler.MarshalToJob(bad_arg_payload)

  def testMarshalAttempt_InvalidCasUrlOrDigestRejected(self):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    test_args = job_handler.MarshalArguments(TEST_ARGS)
    new_args = new_module._ArgumentsWithConfiguration(test_args)
    quests = new_module._GenerateQuests(new_args)
    change_data = job_handler.MarshalToChange(copy.deepcopy(TEST_CHANGE))

    for bad_url in (
        'https://example.com/projects/foo/blobs/abc/1/tree',
        0,
        False,
    ):
      bad_build_url = copy.deepcopy(TEST_ATTEMPT)
      bad_build_url['executions'][0]['details'][1]['url'] = bad_url
      with self.assertRaises(ValueError):
        job_handler.MarshalToAttempt(quests, change_data, bad_build_url)

      bad_test_url = copy.deepcopy(TEST_ATTEMPT)
      bad_test_url['executions'][1]['details'][2]['url'] = bad_url
      with self.assertRaises(ValueError):
        job_handler.MarshalToAttempt(quests, change_data, bad_test_url)

    for bad_digest in (
        'not-a-hash/183',
        'a' * 64 + '/not-an-int',
        'a' * 64 + '/²',
        'only-one',
        0,
        False,
    ):
      bad_build_digest = copy.deepcopy(TEST_ATTEMPT)
      bad_build_digest['executions'][0]['details'][1]['value'] = bad_digest
      with self.assertRaises(ValueError):
        job_handler.MarshalToAttempt(quests, change_data, bad_build_digest)

      bad_test_digest = copy.deepcopy(TEST_ATTEMPT)
      bad_test_digest['executions'][1]['details'][2]['value'] = bad_digest
      with self.assertRaises(ValueError):
        job_handler.MarshalToAttempt(quests, change_data, bad_test_digest)

    build_missing_url = copy.deepcopy(TEST_ATTEMPT)
    build_missing_url['executions'][0]['details'][1]['value'] = 'A' * 64 + '/42'
    build_missing_url['executions'][0]['details'][1]['url'] = ''
    with self.assertRaises(ValueError):
      job_handler.MarshalToAttempt(quests, change_data, build_missing_url)

    valid_build = copy.deepcopy(TEST_ATTEMPT)
    valid_build['executions'][0]['details'][1]['value'] = 'A' * 64 + '/42'
    actual = job_handler.MarshalToAttempt(quests, change_data, valid_build)
    self.assertEqual(actual.executions[0]._result_arguments['isolate_hash'],
                     'a' * 64 + '/42')

  def testMarshalAttempt_MissingCasOutputAllowed(self):
    namespaced_stored_object.Set(bot_configurations.BOT_CONFIGURATIONS_KEY,
                                 _TEST_BOT_CONFIGS)
    test_args = job_handler.MarshalArguments(TEST_ARGS)
    new_args = new_module._ArgumentsWithConfiguration(test_args)
    quests = new_module._GenerateQuests(new_args)
    change_data = job_handler.MarshalToChange(copy.deepcopy(TEST_CHANGE))

    no_cas_attempt = copy.deepcopy(TEST_ATTEMPT)
    no_cas_attempt['executions'][1]['details'][2] = {'key': 'isolate'}
    actual = job_handler.MarshalToAttempt(quests, change_data, no_cas_attempt)
    self.assertEqual(actual.executions[1]._result_arguments, {})
