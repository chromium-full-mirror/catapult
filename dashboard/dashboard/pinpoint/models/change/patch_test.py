# Copyright 2016 The Chromium Authors. All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.

from __future__ import print_function
from __future__ import division
from __future__ import absolute_import
import copy
from dashboard.services import gerrit_service

from dashboard.pinpoint.models.change import patch
from dashboard.pinpoint.models import errors
from dashboard.pinpoint import test

_GERRIT_SERVER = 'https://codereview-review.googlesource.com'


def Patch(revision='abc123', server=_GERRIT_SERVER):
  return patch.GerritPatch(server, 'repo~branch~id', revision)


_GERRIT_CHANGE_INFO = {
    '_number': 658277,
    'id': 'repo~branch~id',
    'project': 'chromium/src',
    'subject': 'Subject',
    'current_revision': 'current revision',
    'current_revision_number': 5,
    'revisions': {
        'current revision': {
            '_number': 5,
            'created': '2018-02-01 23:46:56.000000000',
            'uploader': {
                'email': 'author@example.org'
            },
            'fetch': {
                'http': {
                    'url': 'https://googlesource.com/chromium/src',
                    'ref': 'refs/changes/77/658277/5',
                },
            },
            'commit_with_footers': 'Subject\n\nCommit message.\n'
                                   'Change-Id: I0123456789abcdef',
        },
        'other revision': {
            '_number': 4,
            'created': '2018-02-01 23:46:56.000000000',
            'uploader': {
                'email': 'author@example.org'
            },
            'fetch': {
                'http': {
                    'url': 'https://googlesource.com/chromium/src',
                    'ref': 'refs/changes/77/658277/4',
                },
            },
        },
        'yet another revision': {
            '_number': 3,
            'created': '2018-02-01 23:46:56.000000000',
            'uploader': {
                'email': 'author@example.org'
            },
            'fetch': {
                'http': {
                    'url': 'https://googlesource.com/chromium/src',
                    'ref': 'refs/changes/77/658277/3',
                },
            },
            'commit_with_footers': 'Subject\n\nCommit message.\n'
                                   'Change-Id: I0123456789abcdef\n',
        },
    },
    'status': 'NEW',
}
_MERGED_CHANGE_INFO = copy.deepcopy(_GERRIT_CHANGE_INFO)
_MERGED_CHANGE_INFO['status'] = 'MERGED'


class GerritPatchTest(test.TestCase):

  def setUp(self):
    super().setUp()
    self.get_change.return_value = _GERRIT_CHANGE_INFO

  def tearDown(self):
    super().tearDown()
    # reset the default
    self.get_change.return_value = _GERRIT_CHANGE_INFO

  def testPatch(self):
    p = patch.GerritPatch('https://example.com', 'abcdef', '2f0d5c7')

    other_patch = patch.GerritPatch(u'https://example.com', 'abcdef', '2f0d5c7')
    self.assertEqual(p, other_patch)
    self.assertEqual(str(p), '2f0d5c7')
    self.assertEqual(p.id_string, 'https://example.com/abcdef/2f0d5c7')

  def testPatch_WithNewlines(self):
    p = patch.GerritPatch('https://example.com', 'abcdef\n', '2f0d5c7\n')
    self.assertEqual(str(p), '2f0d5c7')
    self.assertEqual(p.id_string, 'https://example.com/abcdef/2f0d5c7')

  def testBuildParameters(self):
    p = Patch('current revision')
    expected = {
        'patch_gerrit_url': _GERRIT_SERVER,
        'patch_issue': 658277,
        'patch_project': 'chromium/src',
        'patch_ref': 'refs/changes/77/658277/5',
        'patch_repository_url': 'https://googlesource.com/chromium/src',
        'patch_set': 5,
        'patch_storage': 'gerrit',
    }
    self.assertEqual(p.BuildParameters(), expected)

  def testAsDict(self):
    p = Patch('current revision')
    expected = {
        'server': _GERRIT_SERVER,
        'change': 'repo~branch~id',
        'revision': 'current revision',
        'url': _GERRIT_SERVER + '/c/chromium/src/+/658277/5',
        'author': 'author@example.org',
        'created': '2018-02-01T23:46:56',
        'subject': 'Subject',
        'message': 'Subject\n\nCommit message.\nChange-Id: I0123456789abcdef',
    }
    self.assertEqual(p.AsDict(), expected)

  def testAsDict_MissingPatch(self):
    p = Patch('unknown revision')
    self.get_change.side_effect = gerrit_service.NotFoundError(
        msg='Change ID not found', headers=None, content=None)
    self.assertEqual(
        p.AsDict(), {
            'server': _GERRIT_SERVER,
            'change': 'repo~branch~id',
            'revision': 'unknown revision',
        })

  def testAsDict_WithNewlines(self):
    p = Patch(revision='current revision\n')
    expected = {
        'server': _GERRIT_SERVER,
        'change': 'repo~branch~id',
        'revision': 'current revision',
        'url': _GERRIT_SERVER + '/c/chromium/src/+/658277/5',
        'author': 'author@example.org',
        'created': '2018-02-01T23:46:56',
        'subject': 'Subject',
        'message': 'Subject\n\nCommit message.\nChange-Id: I0123456789abcdef',
    }
    self.assertEqual(p.AsDict(), expected)

  def testFromDataUrl(self):
    p = patch.GerritPatch.FromData(_GERRIT_SERVER + '/c/repo/+/658277')
    self.assertEqual(p, Patch('current revision'))

  def testFromDataDict(self):
    p = patch.GerritPatch.FromData({
        'server': _GERRIT_SERVER,
        'change': 658277,
        'revision': 4,
    })
    self.assertEqual(p, Patch('other revision'))

  def testFromUrl(self):
    p = patch.GerritPatch.FromUrl(_GERRIT_SERVER + '/c/repo/+/658277/4')
    self.assertEqual(p, Patch('other revision'))

  def testFromUrlAlternateFormat(self):
    p = patch.GerritPatch.FromUrl(_GERRIT_SERVER + '/c/658277')
    self.assertEqual(p, Patch('current revision'))

  def testFromUrlAlternateFormatWithRevision(self):
    p = patch.GerritPatch.FromUrl(_GERRIT_SERVER + '/c/658277/3')
    self.assertEqual(p, Patch('yet another revision'))

  def testFromGitClIssueUrl(self):
    p = patch.GerritPatch.FromUrl(_GERRIT_SERVER + '/658277/')
    self.assertEqual(p, Patch('current revision'))

  def testFromUrlWithHash(self):
    p = patch.GerritPatch.FromUrl(_GERRIT_SERVER + '/#/c/repo/+/658277')
    self.assertEqual(p, Patch('current revision'))

  def testFromUrlBadUrl(self):
    with self.assertRaises(errors.BuildGerritURLInvalid):
      patch.GerritPatch.FromUrl('https://example.com/not/a/gerrit/url')

  def testGetServerChangeRevisionFromUrl(self):
    # Case 1: change_rev_match with revision
    url = 'https://chromium-review.googlesource.com/c/chromium/src/+/12345/6'
    self.assertEqual(
        patch.GerritPatch.GetServerChangeRevisionFromUrl(url),
        ('https://chromium-review.googlesource.com', '12345', '6'))

    # Case 2: change_rev_match without revision
    url = 'https://chromium-review.googlesource.com/c/chromium/src/+/12345'
    self.assertEqual(
        patch.GerritPatch.GetServerChangeRevisionFromUrl(url),
        ('https://chromium-review.googlesource.com', '12345', None))

    # Case 3: change_match without trailing slash
    url = 'https://chromium-review.googlesource.com/12345'
    self.assertEqual(
        patch.GerritPatch.GetServerChangeRevisionFromUrl(url),
        ('https://chromium-review.googlesource.com', '12345', None))

    # Case 4: change_match with trailing slash
    url = 'https://chromium-review.googlesource.com/12345/'
    self.assertEqual(
        patch.GerritPatch.GetServerChangeRevisionFromUrl(url),
        ('https://chromium-review.googlesource.com', '12345', None))

    # Case 5: redirector_match with revision
    url = 'https://chromium-review.googlesource.com/c/12345/2'
    self.assertEqual(
        patch.GerritPatch.GetServerChangeRevisionFromUrl(url),
        ('https://chromium-review.googlesource.com', '12345', '2'))

    # Case 6: redirector_match without revision
    url = 'https://chromium-review.googlesource.com/c/12345'
    self.assertEqual(
        patch.GerritPatch.GetServerChangeRevisionFromUrl(url),
        ('https://chromium-review.googlesource.com', '12345', None))

    # Case 7: git.corp.google.com URL
    url = 'https://chromium-review.git.corp.google.com/c/chromium/src/+/12345/6'
    self.assertEqual(
        patch.GerritPatch.GetServerChangeRevisionFromUrl(url),
        ('https://chromium-review.googlesource.com', '12345', '6'))

  def testFromDict(self):
    p = patch.GerritPatch.FromDict({
        'server': _GERRIT_SERVER,
        'change': 658277,
        'revision': 4,
    })
    self.assertEqual(p, Patch('other revision'))

  def testFromDict_MergedPatch(self):
    self.get_change.return_value = _MERGED_CHANGE_INFO
    # _MERGED_CHANGE_INFO['current_revision_number'] is 5.
    # The logic should decrement it to 4, which matches 'other revision'.
    p = patch.GerritPatch.FromDict({
        'server': _GERRIT_SERVER,
        'change': 658277,
    })
    self.assertEqual(p.revision, 'other revision')

  def testFromDict_MergedPatch_WithExplicitRevision(self):
    self.get_change.return_value = _MERGED_CHANGE_INFO
    # _MERGED_CHANGE_INFO['current_revision_number'] is 5.
    # Explicitly providing revision 5 should also result in it being
    # decremented to 4.
    p = patch.GerritPatch.FromDict({
        'server': _GERRIT_SERVER,
        'change': 658277,
        'revision': 5,
    })
    self.assertEqual(p.revision, 'other revision')

  def testFromDict_NewPatch(self):
    self.get_change.return_value = _GERRIT_CHANGE_INFO
    # _GERRIT_CHANGE_INFO['status'] is 'NEW'.
    # It should NOT decrement the revision.
    p = patch.GerritPatch.FromDict({
        'server': _GERRIT_SERVER,
        'change': 658277,
    })
    self.assertEqual(p.revision, 'current revision')

  def testFromDict_MergedPatch_WithOlderRevision(self):
    self.get_change.return_value = _MERGED_CHANGE_INFO
    # _MERGED_CHANGE_INFO['current_revision_number'] is 5.
    # Providing revision 4 should NOT result in it being decremented,
    # because it's not the current one.
    p = patch.GerritPatch.FromDict({
        'server': _GERRIT_SERVER,
        'change': 658277,
        'revision': 4,
    })
    self.assertEqual(p.revision, 'other revision')

  def testFromUrl_UntrustedServer(self):
    for url in (
        'https://evil.example/c/658277',
        'https://evil.example/c/repo/+/658277',
        'https://evil.example/658277',
        'http://chromium-review.googlesource.com/c/658277',
        'HTTP://chromium-review.googlesource.com/c/658277',
        'ftp://chromium-review.googlesource.com/c/658277',
        '//chromium-review.googlesource.com/c/658277',
        'https://chromium-review.googlesource.com@evil.example/c/658277',
        'https://x-review.googlesource.com@evil.example/c/658277',
        'https://chromium-review.googlesource.com\\@evil.example/c/658277',
        'https://user:pass@chromium-review.googlesource.com/c/658277',
        'https://chromium-review.googlesource.com:8443/c/658277',
        'https://chromium-review.googlesource.com:443/c/658277',
        'https://chromium-review.googlesource.com./c/658277',
        'https://chromium-review.googlesource.com.evil.example/c/658277',
        'https://CHROMIUM-REVIEW.GOOGLESOURCE.COM.EVIL.EXAMPLE/c/658277',
        'https://chromium-review.git.corp.google.com.evil.example/c/658277',
        'https://evil.example/chromium-review.googlesource.com/+/658277',
        'https://chromium.googlesource.com/c/658277',
        'https://review.googlesource.com/c/658277',
        'https://evil-googlesource.com/c/658277',
        'https://[::1]/c/658277',
    ):
      with self.assertRaises(errors.BuildGerritURLInvalid, msg=url):
        patch.GerritPatch.FromUrl(url)
    self.get_change.assert_not_called()

  def testFromDict_UntrustedServer(self):
    for server in (
        'https://evil.example',
        'http://chromium-review.googlesource.com',
        'chromium-review.googlesource.com',
        'https://chromium-review.googlesource.com@evil.example',
        'https://chromium-review.googlesource.com:8443',
        'https://chromium-review.googlesource.com.',
        'https://chromium-review.googlesource.com.evil.example',
        'https://chromium-review.googlesource.com/evil',
        'https://chromium-review.googlesource.com?x=1',
        'https://chromium-review.googlesource.com#x',
        'https://\u212aaa-review.googlesource.com',
        '',
        None,
    ):
      with self.assertRaises(ValueError, msg=repr(server)):
        patch.GerritPatch.FromDict({
            'server': server,
            'change': 658277,
        })
    self.get_change.assert_not_called()

  def testFromUrl_TrustedServer(self):
    for url, server in (
        ('https://chromium-review.googlesource.com/c/chromium/src/+/658277',
         'https://chromium-review.googlesource.com'),
        ('https://chrome-internal-review.googlesource.com/c/658277',
         'https://chrome-internal-review.googlesource.com'),
        ('https://chromium-review.git.corp.google.com/c/658277',
         'https://chromium-review.googlesource.com'),
        ('https://chrome-internal-review.git.corp.google.com/658277',
         'https://chrome-internal-review.googlesource.com'),
        ('https://Chromium-Review.GoogleSource.com/c/658277',
         'https://chromium-review.googlesource.com'),
        ('HTTPS://Chromium-Review.GoogleSource.com/c/chromium/src/+/658277',
         'https://chromium-review.googlesource.com'),
    ):
      self.get_change.reset_mock()
      p = patch.GerritPatch.FromUrl(url)
      self.assertEqual(p.server, server)
      self.get_change.assert_called_once_with(
          server, '658277', fields=('ALL_REVISIONS',))

  def testFromDict_TrustedServer(self):
    for given, server in (
        ('https://chromium-review.googlesource.com',
         'https://chromium-review.googlesource.com'),
        ('https://chromium-review.googlesource.com/',
         'https://chromium-review.googlesource.com'),
        ('https://chrome-internal-review.git.corp.google.com',
         'https://chrome-internal-review.googlesource.com'),
    ):
      self.get_change.reset_mock()
      p = patch.GerritPatch.FromDict({'server': given, 'change': 658277})
      self.assertEqual(p.server, server)
      self.get_change.assert_called_once_with(
          server, '658277', fields=('ALL_REVISIONS',))
