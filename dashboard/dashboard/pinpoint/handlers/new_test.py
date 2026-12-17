# Copyright 2017 The Chromium Authors. All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.

from __future__ import print_function
from __future__ import division
from __future__ import absolute_import

import json
from unittest import mock

from dashboard.api import api_auth
from dashboard.common import datastore_hooks
from dashboard.common import namespaced_stored_object
from dashboard.common import stored_object
from dashboard.common import testing_common
from dashboard.common import utils
from dashboard.services import perf_issue_service_client
from dashboard.pinpoint import test
from dashboard.pinpoint.handlers import new
from dashboard.pinpoint.models import job as job_module
from dashboard.pinpoint.models import quest as quest_module
from dashboard.pinpoint.models.change import change_test

_GERRIT_SERVER = 'https://codereview-review.googlesource.com'
_JOB_URL_HOST = 'https://localhost:80'

# All arguments must have string values.
_BASE_REQUEST = {
    'target': 'telemetry_perf_tests',
    'configuration': 'chromium-rel-mac11-pro',
    'benchmark': 'speedometer',
    'bug_id': '12345',
    'base_git_hash': '3',
    'start_git_hash': '1',
    'end_git_hash': '3',
    'story': 'speedometer',
    'comparison_mode': 'performance',
    'initial_attempt_count': '10'
}

# TODO: Make this agnostic to the parameters the Quests take.
_CONFIGURATION_ARGUMENTS = {
    'browser': 'release',
    'builder': 'Mac Builder',
    'bucket': 'luci.chrome.try',
    'dimensions': '[{"key": "pool", "value": "cool pool"}]',
    'repository': 'chromium',
    'swarming_server': 'https://chromium-swarm.appspot.com',
}


_REAL_IS_TRYJOB_USER = utils.IsTryjobUser


class _NewTest(test.TestCase):

  def setUp(self):
    super().setUp()

    self.SetCurrentUserOAuth(testing_common.INTERNAL_USER)
    self.SetCurrentClientIdOAuth(api_auth.OAUTH_CLIENT_ID_ALLOWLIST[0])

    key = namespaced_stored_object.NamespaceKey('bot_configurations',
                                                datastore_hooks.INTERNAL)
    config_with_args = _CONFIGURATION_ARGUMENTS.copy()
    config_with_args.update({'extra_test_args': '--experimental-flag'})
    config_with_target = _CONFIGURATION_ARGUMENTS.copy()
    config_with_target.update({
        'target': 'custom_perf_tests_module',
        'command': ['luci-auth', 'context', '--', 'bin/run_custom_perf_tests'],
        'relative_cwd': 'out/shared-Release',
    })
    config_with_task_fields = _CONFIGURATION_ARGUMENTS.copy()
    config_with_task_fields.update({
        'cipd_input': '{"packages": [{"packageName": "pkg", "version": "v"}]}',
        'caches': '[{"name": "xcode", "path": "Xcode.app"}]',
        'command': ['run', 'test'],
        'relative_cwd': 'out/Configured',
    })
    config_with_bad_server = _CONFIGURATION_ARGUMENTS.copy()
    config_with_bad_server['swarming_server'] = 'https://example.com'
    config_with_bad_bucket = _CONFIGURATION_ARGUMENTS.copy()
    config_with_bad_bucket['bucket'] = 'luci.chrome.ci'
    stored_object.Set(
        key, {
            'chromium-rel-mac11-pro': _CONFIGURATION_ARGUMENTS,
            'test-config-with-args': config_with_args,
            'test-config-with-target': config_with_target,
            'test-config-with-task-fields': config_with_task_fields,
            'test-config-with-bad-server': config_with_bad_server,
            'test-config-with-bad-bucket': config_with_bad_bucket,
            'test-config-alias': {
                'alias': 'test-config-with-target'
            },
        })


@mock.patch('dashboard.services.swarming.GetAliveBotsByDimensions',
            mock.MagicMock(return_value=["a"]))
class NewAuthTest(_NewTest):

  @mock.patch.object(api_auth, 'Authorize',
                     mock.MagicMock(side_effect=api_auth.NotLoggedInError()))
  def testPost_NotLoggedIn(self):
    self.SetCurrentUserOAuth(None)

    response = self.Post('/api/new', _BASE_REQUEST, status=401)
    result = json.loads(response.body)
    self.assertEqual(result, {'error': 'User not authenticated'})

  @mock.patch.object(api_auth, 'Authorize',
                     mock.MagicMock(side_effect=api_auth.OAuthError()))
  def testFailsOauth(self):
    self.SetCurrentUserOAuth(testing_common.EXTERNAL_USER)

    response = self.Post('/api/new', _BASE_REQUEST, status=403)
    result = json.loads(response.body)
    self.assertEqual(result, {'error': 'User authentication error'})


@mock.patch('dashboard.services.perf_issue_service_client.PostIssueComment',
            mock.MagicMock())
@mock.patch.object(utils, 'ServiceAccountHttp', mock.MagicMock())
@mock.patch.object(api_auth, 'Authorize', mock.MagicMock())
@mock.patch.object(utils, 'IsTryjobUser', mock.MagicMock())
@mock.patch('dashboard.services.swarming.GetAliveBotsByDimensions',
            mock.MagicMock(return_value=["a"]))
@mock.patch('dashboard.common.cloud_metric.PublishPinpointJobStatusMetric',
            mock.MagicMock())
@mock.patch('dashboard.common.cloud_metric._PublishTSCloudMetric',
            mock.MagicMock())
class NewTest(_NewTest):

  def testPost(self):
    response = self.Post('/api/new', _BASE_REQUEST, status=200)
    result = json.loads(response.body)
    self.assertIn('jobId', result)
    self.assertEqual(result['jobUrl'],
                     _JOB_URL_HOST + '/job/%s' % result['jobId'])

  def testNoConfiguration(self):
    request = dict(_BASE_REQUEST)
    request.update(_CONFIGURATION_ARGUMENTS)
    del request['configuration']
    request['quests'] = 'FindIsolate,RunGTest'
    request['command'] = '["echo", "hello"]'
    with mock.patch('dashboard.services.swarming.GetAliveBotsByDimensions',
                    mock.MagicMock(return_value=['a'])) as get_alive_bots:
      response = self.Post('/api/new', request, status=400)
    self.assertIn('error', json.loads(response.body))
    get_alive_bots.assert_not_called()
    self.assertEqual(job_module.Job.query().fetch(), [])

  def testBadConfiguration(self):
    request = dict(_BASE_REQUEST)
    request.update(_CONFIGURATION_ARGUMENTS)
    request['configuration'] = 'lalala'
    response = self.Post('/api/new', request, status=400)
    result = json.loads(response.body)
    self.assertIn('error', result)

  def testBrowserOverride(self):
    request = dict(_BASE_REQUEST)
    request['browser'] = 'debug'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertIsInstance(job.state._quests[1], quest_module.RunTelemetryTest)
    self.assertIn('debug', job.state._quests[1]._extra_args)
    self.assertNotIn('release', job.state._quests[1]._extra_args)

  def testComparisonModeFunctional(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'functional'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.comparison_mode, 'functional')

  def testComparisonModePerformance(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'performance'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.comparison_mode, 'performance')

  def testComparisonModePerformance_ApplyPatch(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'performance'
    request['patch'] = _GERRIT_SERVER + '/c/foo/bar/+/123'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.comparison_mode, 'performance')
    self.assertEqual(job.state._changes[0].id_string,
                     'chromium@1 + %s/repo~branch~id/abc123' % _GERRIT_SERVER)
    self.assertEqual(job.state._changes[1].id_string,
                     'chromium@3 + %s/repo~branch~id/abc123' % _GERRIT_SERVER)

  def testComparisonModeTry(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.comparison_mode, 'try')
    self.assertEqual(job.state._changes[0].id_string, 'chromium@3')
    self.assertEqual(job.state._changes[1].id_string, 'chromium@3')

  def testDifferentAttemptCount(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    request['initial_attempt_count'] = '2'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.state._initial_attempt_count, 2)

  def testComparisonModeTry_ApplyPatch(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    request['patch'] = _GERRIT_SERVER + '/c/foo/bar/+/123'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.comparison_mode, 'try')
    self.assertEqual(job.state._changes[0].id_string, 'chromium@3')
    self.assertEqual(job.state._changes[1].id_string,
                     'chromium@3 + %s/repo~branch~id/abc123' % _GERRIT_SERVER)

  def testComparisonModeTry_InvalidPatch(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    request['patch'] = _GERRIT_SERVER + '/c/123/4'
    response = self.Post('/api/new', request, status=400)
    self.assertIn('error', json.loads(response.body))

  def testComparisonModeTry_ApplyBaseAndExperimentPatchLegacy(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    request['base_patch'] = _GERRIT_SERVER + '/c/foo/bar/+/122'
    request['patch'] = _GERRIT_SERVER + '/c/foo/bar/+/123'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.comparison_mode, 'try')
    self.assertEqual(job.state._changes[1].id_string,
                     'chromium@3 + %s/repo~branch~id/abc123' % _GERRIT_SERVER)
    self.assertEqual(job.state._changes[0].id_string,
                     'chromium@3 + %s/repo~branch~id/abc123' % _GERRIT_SERVER)

  def testComparisonModeTry_ApplyBaseAndExperimentPatch(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    request['base_patch'] = _GERRIT_SERVER + '/c/foo/bar/+/122'
    request['experiment_patch'] = _GERRIT_SERVER + '/c/foo/bar/+/123'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.comparison_mode, 'try')
    self.assertEqual(job.state._changes[1].id_string,
                     'chromium@3 + %s/repo~branch~id/abc123' % _GERRIT_SERVER)
    self.assertEqual(job.state._changes[0].id_string,
                     'chromium@3 + %s/repo~branch~id/abc123' % _GERRIT_SERVER)

  def testComparisonModeTry_BaseAndExpFlags(self):
    request = dict(_BASE_REQUEST)
    disable_infobar_arg = \
      '--extra-browser-args=--disable-features=SessionRestoreInfobar'
    del request['end_git_hash']
    del request['start_git_hash']
    request['comparison_mode'] = 'try'
    base_args = [
        '--extra-browser-args',
        'something',
    ]
    exp_args = [
        '--extra-browser-args',
        'something-else',
    ]
    expected_base_args = list(base_args)
    expected_base_args.append(disable_infobar_arg)
    expected_exp_args = list(exp_args)
    expected_exp_args.append(disable_infobar_arg)
    request['base_extra_args'] = json.dumps(base_args)
    request['experiment_extra_args'] = json.dumps(exp_args)
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.comparison_mode, 'try')
    self.assertEqual(
        str(job.state._changes[0]),
        'base: chromium@3 (%s) (Variant: 0)' % (', '.join(expected_base_args)),
    )
    self.assertEqual(
        str(job.state._changes[1]),
        'exp: chromium@3 (%s) (Variant: 1)' % (', '.join(expected_exp_args)),
    )

  def testComparisonModeTry_CrossbenchNoExtraBrowserFlagsWrapping(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    request['benchmark'] = 'speedometer3.crossbench'
    request['base_extra_args'] = '--enable-features=MyFeatureA'
    request['experiment_extra_args'] = '--enable-features=MyFeatureB'

    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertIn('--enable-features=MyFeatureA', str(job.state._changes[0]))
    self.assertNotIn('--extra-browser-args="--enable-features=MyFeatureA"',
                     str(job.state._changes[0]))
    self.assertIn('--enable-features=MyFeatureB', str(job.state._changes[1]))
    self.assertNotIn('--extra-browser-args="--enable-features=MyFeatureB"',
                     str(job.state._changes[1]))


  def testComparisonModeTry_WrapsBareFeatureFlags(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    request['base_extra_args'] = '--disable-features="MyFeatureA"'
    request['experiment_extra_args'] = '--enable-features=MyFeatureB'

    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.state._changes[0].change_args, [
        '--extra-browser-args=--disable-features=MyFeatureA',
        '--extra-browser-args=--disable-features=SessionRestoreInfobar',
    ])
    self.assertEqual(job.state._changes[1].change_args, [
        '--extra-browser-args=--enable-features=MyFeatureB',
        '--extra-browser-args=--disable-features=SessionRestoreInfobar',
    ])

  def testComparisonModeTry_DoesNotDoubleWrapFeatureFlags(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    request['base_extra_args'] = json.dumps(
        ['--extra-browser-args=--disable-features=MyFeatureA'])
    request['experiment_extra_args'] = json.dumps(
        ['--extra-browser-args', '--disable-features=MyFeatureB'])

    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.state._changes[0].change_args, [
        '--extra-browser-args=--disable-features=MyFeatureA',
        '--extra-browser-args=--disable-features=SessionRestoreInfobar',
    ])
    self.assertEqual(job.state._changes[1].change_args, [
        '--extra-browser-args',
        '--disable-features=MyFeatureB',
        '--extra-browser-args=--disable-features=SessionRestoreInfobar',
    ])

  def testComparisonModeTry_BaseNoPatchAndExperimentCommitPatch(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    request['end_git_hash'] = '60061ec0de'
    request['experiment_patch'] = _GERRIT_SERVER + '/c/foo/bar/+/123'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.comparison_mode, 'try')
    self.assertEqual(
        job.state._changes[1].id_string,
        'chromium@60061ec0de + %s/repo~branch~id/abc123' % _GERRIT_SERVER)
    self.assertEqual(job.state._changes[0].id_string, 'chromium@3')

  def testComparisonModeTry_MissingRequiredArgs(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    del request['story']
    response = self.Post('/api/new', request, status=400)
    self.assertIn('error', json.loads(response.body))

  def testComparisonModeTry_MissingBaseGitHash(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    del request['base_git_hash']
    response = self.Post('/api/new', request, status=400)
    self.assertIn('error', json.loads(response.body))

  def testComparisonModeTry_SupportDebugTrace(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    request['end_git_hash'] = 'f00d'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.comparison_mode, 'try')
    self.assertEqual(job.state._changes[0].id_string, 'chromium@3')
    self.assertEqual(job.state._changes[1].id_string, 'chromium@f00d')

  def testComparisonModeTry_SupportDebugTraceWithPatch(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'try'
    request['end_git_hash'] = 'f00d'
    request['patch'] = _GERRIT_SERVER + '/c/foo/bar/+/123'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.comparison_mode, 'try')
    self.assertEqual(job.state._changes[0].id_string,
                     'chromium@3 + %s/repo~branch~id/abc123' % _GERRIT_SERVER)
    self.assertEqual(
        job.state._changes[1].id_string,
        'chromium@f00d + %s/repo~branch~id/abc123' % _GERRIT_SERVER)

  def testComparisonModeUnknown(self):
    request = dict(_BASE_REQUEST)
    request['comparison_mode'] = 'invalid comparison mode'
    response = self.Post('/api/new', request, status=400)
    self.assertIn('error', json.loads(response.body))

  def testComparisonMagnitude(self):
    request = dict(_BASE_REQUEST)
    request['comparison_magnitude'] = '123.456'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.state._comparison_magnitude, 123.456)

  def testQuests(self):
    request = dict(_BASE_REQUEST)
    request['quests'] = ['FindIsolate', 'RunTelemetryTest']
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(len(job.state._quests), 2)
    self.assertIsInstance(job.state._quests[0], quest_module.FindIsolate)
    self.assertIsInstance(job.state._quests[1], quest_module.RunTelemetryTest)

  def testQuestsString(self):
    request = dict(_BASE_REQUEST)
    request['quests'] = 'FindIsolate,RunTelemetryTest'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(len(job.state._quests), 2)
    self.assertIsInstance(job.state._quests[0], quest_module.FindIsolate)
    self.assertIsInstance(job.state._quests[1], quest_module.RunTelemetryTest)

  def testUnknownQuest(self):
    request = dict(_BASE_REQUEST)
    request['quests'] = 'FindIsolate,UnknownQuest'
    response = self.Post('/api/new', request, status=400)
    self.assertIn('error', json.loads(response.body))

  def testWithChanges(self):
    request = dict(_BASE_REQUEST)
    del request['start_git_hash']
    del request['end_git_hash']
    request['changes'] = json.dumps([{
        'commits': [{
            'repository': 'chromium',
            'git_hash': '1'
        }]
    }, {
        'commits': [{
            'repository': 'chromium',
            'git_hash': '3'
        }]
    }])

    response = self.Post('/api/new', request, status=200)
    result = json.loads(response.body)
    self.assertIn('jobId', result)
    self.assertEqual(result['jobUrl'],
                     _JOB_URL_HOST + '/job/%s' % result['jobId'])

  def testWithPatch(self):
    request = dict(_BASE_REQUEST)
    request['patch'] = _GERRIT_SERVER + '/c/foo/bar/+/123'

    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(_GERRIT_SERVER, job.gerrit_server)
    self.assertEqual('repo~branch~id', job.gerrit_change_id)

  def testMissingTarget(self):
    request = dict(_BASE_REQUEST)
    del request['target']
    response = self.Post('/api/new', request, status=200)
    self.assertNotIn('error', json.loads(response.body))

  def testEmptyTarget(self):
    request = dict(_BASE_REQUEST)
    request['target'] = ''
    response = self.Post('/api/new', request, status=200)
    self.assertNotIn('error', json.loads(response.body))

  def testFallbackTarget(self):
    request = dict(_BASE_REQUEST)
    request['target'] = 'performance_test_suite_android_chrome'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    quests = job.state._quests
    # Make sure we only have one quest with a fallback target and its fallback
    # target is performance_test_suite.
    self.assertEqual(
        ['performance_test_suite'],
        [q._fallback_target for q in quests if hasattr(q, '_fallback_target')])

  def testConfigurationTargetOverridesRequestTarget(self):
    # The web UI and the dashboard bisect, try and culprit verification paths
    # send a Telemetry target guessed from the bot and benchmark names.
    for configuration in ('test-config-with-target', 'test-config-alias'):
      for comparison_mode in ('performance', 'try'):
        with self.subTest(
            configuration=configuration, comparison_mode=comparison_mode):
          request = dict(_BASE_REQUEST)
          request.update({
              'configuration': configuration,
              'comparison_mode': comparison_mode,
              'target': 'performance_test_suite',
          })
          response = self.Post('/api/new', request, status=200)
          job = job_module.JobFromId(json.loads(response.body)['jobId'])
          quests = job.state._quests
          self.assertEqual(len(quests), 3)
          self.assertIsInstance(quests[0], quest_module.FindIsolate)
          self.assertEqual(quests[0]._target, 'custom_perf_tests_module')
          self.assertIsNone(quests[0]._fallback_target)
          self.assertIsInstance(quests[1], quest_module.RunGTest)
          self.assertEqual(
              quests[1].command,
              ['luci-auth', 'context', '--', 'bin/run_custom_perf_tests'])
          self.assertEqual(quests[1].relative_cwd, 'out/shared-Release')

  def testConfigurationTargetWithoutRequestTarget(self):
    request = dict(_BASE_REQUEST)
    del request['target']
    request['configuration'] = 'test-config-with-target'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    quests = job.state._quests
    self.assertEqual(quests[0]._target, 'custom_perf_tests_module')
    self.assertIsInstance(quests[1], quest_module.RunGTest)

  def testRequestTargetUsedWhenConfigurationHasNoTarget(self):
    request = dict(_BASE_REQUEST)
    request['target'] = 'performance_test_suite'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    quests = job.state._quests
    self.assertEqual(quests[0]._target, 'performance_test_suite')
    self.assertIsInstance(quests[1], quest_module.RunTelemetryTest)

  def testInvalidTestConfig(self):
    request = dict(_BASE_REQUEST)
    del request['configuration']
    response = self.Post('/api/new', request, status=400)
    self.assertIn('error', json.loads(response.body))

  def testInvalidBug(self):
    request = dict(_BASE_REQUEST)
    request['bug_id'] = 'not_an_int'
    response = self.Post('/api/new', request, status=400)
    self.assertEqual({'error': new._ERROR_BUG_ID}, json.loads(response.body))

  def testEmptyBug(self):
    request = dict(_BASE_REQUEST)
    request['bug_id'] = ''
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertIsNone(job.bug_id)

  def testPin(self):
    request = dict(_BASE_REQUEST)
    request['pin'] = _GERRIT_SERVER + '/c/foo/bar/+/123'

    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.state._pin, change_test.Change(patch=True))

  def testPin_UntrustedHost(self):
    request = dict(_BASE_REQUEST)
    request['pin'] = 'https://evil.example/c/foo/bar/+/123'
    response = self.Post('/api/new', request, status=400)
    self.assertIn('Invalid url: https://evil.example/c/foo/bar/+/123',
                  json.loads(response.body)['error'])

  def testPatch_UntrustedHost(self):
    request = dict(_BASE_REQUEST)
    request['patch'] = 'https://evil.example/c/foo/bar/+/123'
    response = self.Post('/api/new', request, status=400)
    self.assertIn('Invalid url: https://evil.example/c/foo/bar/+/123',
                  json.loads(response.body)['error'])

  def testChanges_UntrustedHost(self):
    request = dict(_BASE_REQUEST)
    request['changes'] = json.dumps([{
        'commits': [{
            'repository': 'chromium',
            'git_hash': '1'
        }],
        'patch': {
            'server': 'https://evil.example',
            'change': 123
        },
    }])
    response = self.Post('/api/new', request, status=400)
    self.assertIn('Invalid Gerrit server', json.loads(response.body)['error'])

  def testValidTags(self):
    request = dict(_BASE_REQUEST)
    request['tags'] = json.dumps({'key': 'value'})
    response = self.Post('/api/new', request, status=200)
    result = json.loads(response.body)
    self.assertIn('jobId', result)

  def testInvalidTags(self):
    request = dict(_BASE_REQUEST)
    request['tags'] = json.dumps(['abc'])
    response = self.Post('/api/new', request, status=400)
    self.assertIn('error', json.loads(response.body))

  def testInvalidTagType(self):
    request = dict(_BASE_REQUEST)
    request['tags'] = json.dumps({'abc': 123})
    response = self.Post('/api/new', request, status=400)
    self.assertIn('error', json.loads(response.body))

  def testInvalidPriority(self):
    request = dict(_BASE_REQUEST)
    request['priority'] = 'unsupported'
    response = self.Post('/api/new', request, status=400)
    self.assertIn('error', json.loads(response.body))

  def testPriorityIsAString(self):
    request = dict(_BASE_REQUEST)
    request['priority'] = '10'
    response = self.Post('/api/new', request, status=200)
    self.assertNotIn('error', json.loads(response.body))

  @mock.patch.object(utils, 'IsAllowedToDelegate',
                     mock.MagicMock(return_value=True))
  def testUserFromParams(self):
    request = dict(_BASE_REQUEST)
    request['user'] = 'foo@example.org'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.user, 'foo@example.org')

  @mock.patch.object(utils, 'IsAllowedToDelegate',
                     mock.MagicMock(return_value=True))
  def testUserFromParams_IsStrippedAndStoredAsGiven(self):
    request = dict(_BASE_REQUEST)
    request['user'] = ' Foo@Example.org '
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.user, 'Foo@Example.org')

  def testUserFromParams_WhitespaceOnly(self):
    request = dict(_BASE_REQUEST)
    request['user'] = '   '
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.user, testing_common.INTERNAL_USER.email())

  def _AssertUserDelegationLog(self, logs, check, enforced):
    expected = '[UserDelegation] check=%s requester=%s user=%s enforced=%s' % (
        check, testing_common.INTERNAL_USER.email(), 'foo@example.org',
        enforced)
    self.assertTrue(
        any(line.endswith(expected) for line in logs.output), logs.output)

  @mock.patch.object(new, '_ENFORCE_USER_DELEGATION', True)
  @mock.patch.object(utils, 'IsAllowedToDelegate',
                     mock.MagicMock(return_value=False))
  def testUserFromParams_RequesterNotAllowedToDelegate_Enforced(self):
    request = dict(_BASE_REQUEST)
    request['user'] = 'foo@example.org'
    with self.assertLogs(level='WARNING') as logs:
      response = self.Post('/api/new', request, status=403)
    self._AssertUserDelegationLog(logs, 'requester_not_allowed_to_delegate',
                                  True)
    self.assertIn('error', json.loads(response.body))
    self.assertEqual(0, job_module.Job.query().count())

  @mock.patch.object(new, '_ENFORCE_USER_DELEGATION', False)
  @mock.patch.object(utils, 'IsAllowedToDelegate',
                     mock.MagicMock(return_value=False))
  def testUserFromParams_RequesterNotAllowedToDelegate_NotEnforced(self):
    request = dict(_BASE_REQUEST)
    request['user'] = 'foo@example.org'
    with self.assertLogs(level='WARNING') as logs:
      response = self.Post('/api/new', request, status=200)
    self._AssertUserDelegationLog(logs, 'requester_not_allowed_to_delegate',
                                  False)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.user, 'foo@example.org')

  def _PostWithNamedUserNotTryjobUser(self, status, real_check=False):
    request = dict(_BASE_REQUEST)
    request['user'] = 'foo@example.org'

    def IsTryjobUser(email=''):
      if email != 'foo@example.org':
        return True  # The requester.
      return _REAL_IS_TRYJOB_USER(email) if real_check else False

    # Patch here: the class-level IsTryjobUser mock would win over a method
    # decorator.
    with mock.patch.object(utils, 'IsTryjobUser',
                           mock.MagicMock(side_effect=IsTryjobUser)):
      with self.assertLogs(level='WARNING') as logs:
        response = self.Post('/api/new', request, status=status)
    return response, logs

  @mock.patch.object(new, '_ENFORCE_TRYJOB_USER_CHECK', True)
  @mock.patch.object(utils, 'IsAllowedToDelegate',
                     mock.MagicMock(return_value=True))
  def testUserFromParams_DelegatedUserNotTryjobUser_Enforced(self):
    response, logs = self._PostWithNamedUserNotTryjobUser(403)
    self._AssertUserDelegationLog(logs, 'user_not_tryjob_user', True)
    self.assertIn('error', json.loads(response.body))
    self.assertEqual(0, job_module.Job.query().count())

  @mock.patch.object(new, '_ENFORCE_TRYJOB_USER_CHECK', False)
  @mock.patch.object(utils, 'IsAllowedToDelegate',
                     mock.MagicMock(return_value=True))
  def testUserFromParams_DelegatedUserNotTryjobUser_NotEnforced(self):
    response, logs = self._PostWithNamedUserNotTryjobUser(200)
    self._AssertUserDelegationLog(logs, 'user_not_tryjob_user', False)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.user, 'foo@example.org')

  @mock.patch.object(new, '_ENFORCE_TRYJOB_USER_CHECK', True)
  @mock.patch.object(utils, 'IsAllowedToDelegate',
                     mock.MagicMock(return_value=True))
  @mock.patch.object(utils, 'IsGroupMember',
                     mock.MagicMock(side_effect=utils.GroupMemberAuthFailed))
  def testUserFromParams_MembershipCheckFails_Enforced(self):
    response, logs = self._PostWithNamedUserNotTryjobUser(403, real_check=True)
    self._AssertUserDelegationLog(logs, 'user_not_tryjob_user', True)
    self.assertIn('error', json.loads(response.body))
    self.assertEqual(0, job_module.Job.query().count())

  @mock.patch.object(new, '_ENFORCE_TRYJOB_USER_CHECK', False)
  @mock.patch.object(utils, 'IsAllowedToDelegate',
                     mock.MagicMock(return_value=True))
  @mock.patch.object(utils, 'IsGroupMember',
                     mock.MagicMock(side_effect=utils.GroupMemberAuthFailed))
  def testUserFromParams_MembershipCheckFails_NotEnforced(self):
    response, logs = self._PostWithNamedUserNotTryjobUser(200, real_check=True)
    self._AssertUserDelegationLog(logs, 'user_not_tryjob_user', False)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.user, 'foo@example.org')

  def testUserFromParams_Repeated(self):
    request = list(_BASE_REQUEST.items())
    request += [('user', 'foo@example.org'), ('user', 'bar@example.org')]
    response = self.Post('/api/new', request, status=400)
    self.assertIn('error', json.loads(response.body))
    self.assertEqual(0, job_module.Job.query().count())

  @mock.patch.object(utils, 'IsAllowedToDelegate',
                     mock.MagicMock(return_value=False))
  def testUserFromParams_SameAsRequester(self):
    request = dict(_BASE_REQUEST)
    request['user'] = testing_common.INTERNAL_USER.email()
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.user, testing_common.INTERNAL_USER.email())

  @mock.patch.object(utils, 'IsAllowedToDelegate',
                     mock.MagicMock(return_value=False))
  def testUserFromParams_SameAsRequesterDifferentCase(self):
    request = dict(_BASE_REQUEST)
    request['user'] = testing_common.INTERNAL_USER.email().upper()
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.user, testing_common.INTERNAL_USER.email())

  def testUserFromAuth(self):
    response = self.Post('/api/new', _BASE_REQUEST, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.user, testing_common.INTERNAL_USER.email())

  def testNewHasBenchmarkArgs(self):
    request = dict(_BASE_REQUEST)
    request.update({
        'chart': 'some_chart',
        'story': 'some_story',
        'story_tags': 'some_tag,some_other_tag'
    })
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertIsNotNone(job.benchmark_arguments)
    self.assertEqual('speedometer', job.benchmark_arguments.benchmark)
    self.assertEqual('some_story', job.benchmark_arguments.story)
    self.assertEqual('some_tag,some_other_tag',
                     job.benchmark_arguments.story_tags)
    self.assertEqual('some_chart', job.benchmark_arguments.chart)
    self.assertEqual(None, job.benchmark_arguments.statistic)

  def testNewHasBatchId(self):
    request = dict(_BASE_REQUEST)
    request.update({
        'chart': 'some_chart',
        'story': 'some_story',
        'story_tags': 'some_tag,some_other_tag',
        'batch_id': 'some-identifier',
    })
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.batch_id, 'some-identifier')

  def testNewPostsCreationMessage(self):
    post_issue = perf_issue_service_client.PostIssueComment
    post_issue.return_value = None

    request = dict(_BASE_REQUEST)
    request.update({
        'chart': 'some_chart',
        'story': 'some_story',
        'story_tags': 'some_tag,some_other_tag'
    })
    response = self.Post('/api/new', request, status=200)

    self.assertIsNotNone(
        job_module.JobFromId(json.loads(response.body)['jobId']))
    self.ExecuteDeferredTasks('default')

    post_issue.assert_called_once_with(
        12345, 'chromium', comment=mock.ANY, send_email=False)
    message = post_issue.call_args.kwargs['comment']
    self.assertIn('created and queued', message)

  def testExtraArgsSupported(self):
    request = dict(_BASE_REQUEST)
    request.update({
        'extra_test_args': '["--provided-args"]',
        'configuration': 'test-config-with-args',
    })
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])

    # Validate that the arguments are only the input arguments.
    self.assertEqual(
        job.arguments.get('extra_test_args'), json.dumps(['--provided-args']))

    # And that the RunTest instance has the extra arguments.
    for quest in job.state._quests:
      if isinstance(quest,
                    (quest_module.RunGTest, quest_module.RunTelemetryTest)):
        self.assertIn('--experimental-flag', quest._extra_args)

  def testVrQuest(self):
    request = dict(_BASE_REQUEST)
    request['target'] = 'vr_perf_tests'
    request['browser'] = 'android-chromium-bundle'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(len(job.state._quests), 3)
    self.assertIsInstance(job.state._quests[0], quest_module.FindIsolate)
    self.assertIsInstance(job.state._quests[1], quest_module.RunVrTelemetryTest)
    self.assertIsInstance(job.state._quests[2], quest_module.ReadValue)

  def testSwarmingServerComesFromConfiguration(self):
    request = dict(_BASE_REQUEST)
    request['swarming_server'] = 'https://example.com'
    # A context manager, because the class-level patch would win over a
    # method decorator.
    with mock.patch('dashboard.services.swarming.GetAliveBotsByDimensions',
                    mock.MagicMock(return_value=['a'])) as get_alive_bots:
      response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertEqual(job.state._quests[1]._swarming_server,
                     'https://chromium-swarm.appspot.com')
    get_alive_bots.assert_called_once_with(
        _CONFIGURATION_ARGUMENTS['dimensions'],
        'https://chromium-swarm.appspot.com')

  def testSwarmingTaskOverridesComeFromConfiguration(self):
    request = dict(_BASE_REQUEST)
    request['quests'] = 'FindIsolate,RunGTest'
    request['dimensions'] = '[{"key": "pool", "value": "other pool"}]'
    request['cipd_input'] = '{"packages": []}'
    request['caches'] = '[{"name": "cache", "path": "path"}]'
    request['command'] = '["echo", "hello"]'
    request['relative_cwd'] = 'out/Other'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    quest = job.state._quests[1]
    self.assertIsInstance(quest, quest_module.RunGTest)
    self.assertEqual(quest._dimensions, [{'key': 'pool', 'value': 'cool pool'}])
    self.assertIsNone(quest._cipd_input)
    self.assertIsNone(quest._caches)
    self.assertEqual(quest._command,
                     ['luci-auth', 'context', '--', 'telemetry_perf_tests'])
    self.assertEqual(quest._relative_cwd, 'out/Release')

  def testSwarmingTaskFieldsFromConfigurationWin(self):
    request = dict(_BASE_REQUEST)
    request['configuration'] = 'test-config-with-task-fields'
    request['quests'] = 'FindIsolate,RunGTest'
    request['cipd_input'] = '{"packages": []}'
    request['caches'] = '[]'
    request['command'] = '["echo", "hello"]'
    request['relative_cwd'] = 'out/Other'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    quest = job.state._quests[1]
    self.assertEqual(quest._cipd_input,
                     {'packages': [{
                         'packageName': 'pkg',
                         'version': 'v'
                     }]})
    self.assertEqual(quest._caches, [{'name': 'xcode', 'path': 'Xcode.app'}])
    self.assertEqual(quest._command, ['run', 'test'])
    self.assertEqual(quest._relative_cwd, 'out/Configured')

  def testStoredJobArgumentsDropConfigurationOnlyFields(self):
    request = dict(_BASE_REQUEST)
    request['swarming_server'] = 'https://example.com'
    request['command'] = '["echo", "hello"]'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    self.assertNotIn('swarming_server', job.arguments)
    self.assertNotIn('command', job.arguments)
    self.assertEqual(job.arguments['configuration'], 'chromium-rel-mac11-pro')
    self.assertEqual(job.arguments['benchmark'], 'speedometer')

  def testUnsupportedSwarmingServerInConfiguration(self):
    for quests in ('FindIsolate,RunTelemetryTest', 'FindIsolate'):
      with self.subTest(quests=quests):
        request = dict(_BASE_REQUEST)
        request['configuration'] = 'test-config-with-bad-server'
        request['quests'] = quests
        with mock.patch('dashboard.services.swarming.GetAliveBotsByDimensions',
                        mock.MagicMock(return_value=['a'])) as get_alive_bots:
          response = self.Post('/api/new', request, status=400)
        self.assertIn('error', json.loads(response.body))
        get_alive_bots.assert_not_called()

  def testBuildBucketAndBuilderFromConfigurationWin(self):
    request = dict(_BASE_REQUEST)
    request['bucket'] = 'luci.chrome.ci'
    request['builder'] = 'linux-builder-perf'
    response = self.Post('/api/new', request, status=200)
    job = job_module.JobFromId(json.loads(response.body)['jobId'])
    find_isolate_quest = job.state._quests[0]
    self.assertEqual(find_isolate_quest._bucket, 'luci.chrome.try')
    self.assertEqual(find_isolate_quest._builder_name, 'Mac Builder')
    self.assertNotIn('bucket', job.arguments)
    self.assertNotIn('builder', job.arguments)

  def testUnsupportedBucketInConfiguration(self):
    request = dict(_BASE_REQUEST)
    request['configuration'] = 'test-config-with-bad-bucket'
    with mock.patch('dashboard.services.swarming.GetAliveBotsByDimensions',
                    mock.MagicMock(return_value=['a'])) as get_alive_bots:
      response = self.Post('/api/new', request, status=400)
    self.assertIn('error', json.loads(response.body))
    get_alive_bots.assert_not_called()

  def testArgumentsWithoutConfigurationDropSwarmingTaskFields(self):
    # /api/job also goes through this merge, with or without a configuration.
    arguments = {
        'benchmark': 'speedometer',
        'swarming_server': 'https://chrome-swarming.appspot.com',
        'dimensions': '[{"key": "pool", "value": "other pool"}]',
        'cipd_input': '{"packages": []}',
        'caches': '[]',
        'command': '["echo", "hello"]',
        'relative_cwd': 'out/Other',
        'bucket': 'luci.chrome.ci',
        'builder': 'linux-builder-perf',
    }
    result = new._ArgumentsWithConfiguration(arguments)
    for k in ('swarming_server', 'dimensions', 'cipd_input', 'caches',
              'command', 'relative_cwd', 'bucket', 'builder'):
      self.assertNotIn(k, result)
    self.assertEqual(result['benchmark'], 'speedometer')
