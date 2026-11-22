# rfpkg - a Python library for RPM Packagers
#
# Copyright (C) 2011 Red Hat Inc.
# Author(s): Jesse Keating <jkeating@redhat.com>
# Copyright (C) 2016 - Nicolas Chauvet <kwizart@gmail.com>
#
# This program is free software; you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation; either version 2 of the License, or (at your
# option) any later version.  See http://www.gnu.org/copyleft/gpl.html for
# the full text of the license.

import os
import re
import urllib.parse

import git
import pyrpkg
import rpmfusion_cert

# doc/rfpkg_man_page.py uses the 'cli' import
from . import cli  # noqa
from pyrpkg.utils import cached_property

from .lookaside import RPMFusionLookasideCache


class Commands(pyrpkg.Commands):

    def __init__(self, *args, **kwargs):
        """Init the object and some configuration details."""

        super(Commands, self).__init__(*args, **kwargs)

        # New data
        self.secondary_arch = {
            'ppc': [
                'apmud',
                'libbsr',
                'librtas',
                'libservicelog',
                'libvpd',
                'lsvpd',
                'powerpc-utils',
                'powerpc-utils-papr',
                'powerpc-utils-python',
                'ppc64-diag',
                'ppc64-utils',
                'servicelog',
                'yaboot',
            ], 'arm': ['xorg-x11-drv-omapfb'],
               's390': ['s390utils', 'openssl-ibmca', 'libica', 'libzfcphbaapi']
        }

        self._cert_file = None
        self._ca_cert = None

        # RPM Fusion default namespace
        self.default_namespace = 'free'
        self.source_entry_type = 'bsd'
        self.hashtype = 'sha512'


    def load_user(self):
        """This sets the user attribute, based on the RPM Fusion SSL cert."""
        try:
            self._user = rpmfusion_cert.read_user_cert()
        except Exception as e:
            self.log.warning('Could not read RPM Fusion cert, falling back to '
                           'default method: %s' % e)
            super(Commands, self).load_user()

    @cached_property
    def cert_file(self):
        """A client-side certificate for SSL authentication

        We override this from pyrpkg because we actually need a client-side
        certificate.
        """
        return os.path.expanduser('~/.rpmfusion.cert')

    @cached_property
    def ca_cert(self):
        """A CA certificate to authenticate the server in SSL connections

        We override this from pyrpkg because we actually need a custom
        CA certificate.
        """
        return os.path.expanduser('~/.rpmfusion-server-ca.cert')

    def load_ns(self):
        """Loads the RPM Fusion namespace"""

        self._ns = None
        try:
            if self.distgit_namespaced:
                if self.push_url:
                    parts = urllib.parse.urlparse(self.push_url)

                    path_parts = [p for p in parts.path.split("/") if p]
                    if len(path_parts) >= 2:
                        self._ns = path_parts[-2]
            else:
                self.log.info("Could not find ns, distgit is not namespaced")
        except pyrpkg.rpkgError:
            self.log.debug('Failed to get ns from Git url or pushurl')

        if self.distgit_namespaced:
            if self._ns not in self.distgit_namespaces:
                self.log.warning('namespace {0} is not valid.'
                    ' Use --name and optional --namespace.'
                    ' Falling back to the default namespace {1}'.format(self._ns, self.default_namespace))
                self._ns = self.default_namespace

    @cached_property
    def lookasidecache(self):
        """A helper to interact with the lookaside cache

        We override this because we need a different download path.
        """
        self._cert_file = os.path.expanduser('~/.rpmfusion.cert')

        return RPMFusionLookasideCache(
            self.lookasidehash, self.lookaside, self.lookaside_cgi,
            client_cert=self._cert_file, ca_cert=self._ca_cert, namespace=self.ns,
            attempts=self.lookaside_attempts, delay=self.lookaside_delay)

    def _load_rpmdefines_branch(self, branch, extra_rpmdefines):
        # We only match the top level branch name exactly.
        # Anything else is too dangerous and --dist should be used
        # This regex works until after Fedora 99.
        if re.match(r'f\d\d$', branch):
            self._distval = branch.split('f')[1]
            self._distvar = 'fedora'
            self._disttag = 'fc%s' % self._distval
            self.mockconfig = 'fedora+rpmfusion_%s-%s-%s' % (self.ns, self._distval, self.localarch)
            self.override = 'f%s-%s-override' % (self._distval, self.ns)
            self._distunset = 'rhel'
        # Works until RHEL 99
        elif re.match(r'el\d{1,2}$', branch):
            self._distval = branch.split('el')[1]
            self._distvar = 'rhel'
            self._disttag = 'el%s' % self._distval
            self.mockconfig = 'epel+rpmfusion_%s-%s-%s' % (self.ns, self._distval, self.localarch)
            self.override = 'epel%s-%s-override' % (self._distval, self.ns)
            self._distunset = 'fedora'
        elif re.match(r'el\d{2,}\.\d+$', branch):
            major, minor = branch[2:].split('.')
            self._distval = major
            self._distvar = 'rhel'
            self._disttag = 'el%s_%s' % (major, minor)
            self.mockconfig = 'epel+rpmfusion_%-%s.%s-%s' % (self.ns, major, minor, self.localarch)
            self.override = 'epel%s.%s-override' % (major, minor)
            self._distunset = 'fedora'
        elif re.match(r'el\d+-next$', branch):
            self._distval = re.search(r'\d+', branch).group(0)
            self._distvar = 'rhel'
            self._disttag = 'el%s.next' % self._distval
            self.mockconfig = 'epel-next+rpmfusion_%s-%s-%s' % (self.ns, self._distval, self.localarch)
            self.override = 'epel%s-next-%s-override' % (self._distval, self.ns)
            self._distunset = 'fedora'
        # master
        elif re.match(r'master$', branch):
            self._distval = self._findmasterbranch()
            self._distvar = 'fedora'
            self._disttag = 'fc%s' % self._distval
            self.mockconfig = 'fedora+rpmfusion_%s-rawhide-%s' % (self.ns, self.localarch)
            self.override = None
            self._distunset = 'rhel'
        # If we don't match one of the above, punt
        else:
            if self.dist:
                msg = 'Invalid release \'%s\'.' % branch
                raise pyrpkg.rpkgError(msg)
            else:
                return False
        return True

    # Overloaded property loaders
    def load_rpmdefines(self):
        """Populate rpmdefines based on branch data"""

        # Determine runtime environment
        self._runtime_disttag = self._determine_runtime_env()

        extra_rpmdefines = []

        if not self._load_rpmdefines_branch(self.branch_merge, extra_rpmdefines):
            # If we don't match one of the above, punt
            if self.dist:
                msg = 'Invalid release \'%s\'.' % self.branch_merge
            else:
                msg = ('Could not find release from branch name \'%s\'. '
                       'Please specify with --release.' % self.branch_merge)
            raise pyrpkg.rpkgError(msg)

        self._rpmdefines = ["--define", "_sourcedir %s" % self.layout.sourcedir,
                            "--define", "_specdir %s" % self.layout.specdir,
                            "--define", "_builddir %s" % self.layout.builddir,
                            "--define", "_srcrpmdir %s" % self.layout.srcrpmdir,
                            "--define", "_rpmdir %s" % self.layout.rpmdir,
                            "--define", "_rpmfilename %s" % self.layout.rpmfilename,
                            "--define", "dist %%{?distprefix}.%s" % self._disttag,
                            "--define", "%s %s" % (self._distvar, self._distval),
                            "--eval", "%%undefine %s" % self._distunset,
                            "--define", "%s 1" % self._disttag.replace(".", "_")]
        # print (f'_rpmdefines_rpmdefines {self._rpmdefines}')
        # TODO: consider removing macro "%s 1; it has unknown/dubious functionality"

        # If the runtime is known, and is different from
        # the target, we need to unset the _runtime_disttag
        if self._runtime_disttag:
            if self._disttag != self._runtime_disttag:
                self._rpmdefines.extend(['--eval', '%%undefine %s' %
                                        self._runtime_disttag])

        if extra_rpmdefines:
            self._rpmdefines.extend(extra_rpmdefines)

    def load_target(self):
        """This creates the target attribute based on branch merge"""

        self.load_nameverrel()
        if self.branch_merge == 'master':
            self._target = 'rawhide-%s' % self.ns
        else:
            self._target = '%s-%s' % ( self.branch_merge , self.ns)
        if self._package_name_spec in self.multilib_pkgs and not self.branch_merge.startswith("el") and self.ns in ['free', 'nonfree']:
            self._target += "-multilibs"

    def default_branch_merge(self):
        return "master"

    def _tag2version(self, dest_tag):
        """ get the '26' part of 'f26-foo' string """
        return dest_tag.split('-')[0].replace('f', '')

    def _findmasterbranch(self):
        """Find the right "rpmfusion" for master"""

        # If we already have a koji session, just get data from the source
        if self._kojisession:
            rawhidetarget = self.kojisession.getBuildTarget('rawhide-free')
            return self._tag2version(rawhidetarget['dest_tag_name'])

        # We may not have Fedoras.  Find out what rawhide target does.
        try:
            rawhidetarget = self.anon_kojisession.getBuildTarget('rawhide-free')
        except Exception:
            # We couldn't hit Koji. Continue, because rfpkg may work offline.
            self.log.debug('Unable to query Koji to find rawhide target. Continue offline.')
        else:
            return self._tag2version(rawhidetarget['dest_tag_name'])

        # Create a list of "fedoras"
        fedoras = []

        # Create a regex to find branches that exactly match f##.  Should not
        # catch branches such as f14-foobar
        branchre = r'f\d\d$'

        # Find the repo refs
        for ref in self.repo.refs:
            # Only find the remote refs
            if isinstance(ref, git.RemoteReference):
                # Search for branch name by splitting off the remote
                # part of the ref name and returning the rest.  This may
                # fail if somebody names a remote with / in the name...
                if re.match(branchre, ref.name.split('/', 1)[1]):
                    # Add just the simple f## part to the list
                    fedoras.append(ref.name.split('/')[1])
        if fedoras:
            # Sort the list
            fedoras.sort()
            # Start with the last item, strip the f, add 1, return it.
            return int(fedoras[-1].strip('f')) + 1
        else:
            raise pyrpkg.rpkgError('Unable to find rawhide target')

    def _determine_runtime_env(self):
        """Need to know what the runtime env is, so we can unset anything
           conflicting
        """
        try:
            runtime_os, runtime_version, _ = linux_distribution()
        except Exception:
            return None

        if runtime_os in ['redhat', 'centos']:
            return 'el%s' % runtime_version
        if runtime_os == 'Fedora':
            return 'fc%s' % runtime_version
        if (runtime_os == 'Red Hat Enterprise Linux Server' or
                runtime_os.startswith('CentOS')):
            return 'el{0}'.format(runtime_version.split('.')[0])

        # fall through, return None
        return None

    def construct_build_url(self, *args, **kwargs):
        """Override build URL for RPM Fusion Koji build

        In RPM Fusion Koji, anonymous URL should have prefix "git+https://"
        """
        url = super(Commands, self).construct_build_url(*args, **kwargs)
        if not url.startswith('git'):
            url = 'git+{0}'.format(url)
        return url

    def retire(self, message):
        """Delete all tracked files and commit a new dead.package file

        Use optional message in commit.

        Runs the commands and returns nothing
        """
        cmd = ['git']
        if self.quiet:
            cmd.append('--quiet')
        cmd.extend(['rm', '-rf', '.'])
        self._run_command(cmd, cwd=self.path)

        fd = open(os.path.join(self.path, 'dead.package'), 'w')
        fd.write(message + '\n')
        fd.close()

        cmd = ['git', 'add', os.path.join(self.path, 'dead.package')]
        self._run_command(cmd, cwd=self.path)

        self.commit(message=message)

    def load_kojisession(self, anon=False):
        try:
            return super(Commands, self).load_kojisession(anon)
        except pyrpkg.rpkgAuthError:
            self.log.info("You might want to run rpmfusion-packager-setup "
                          "or rpmfusion-cert -n to regenerate SSL certificate. "
                          "For more info see https://rpmfusion.org/Contributors"
                          "#If_SSL_certificate_expired")
            raise


if __name__ == "__main__":
    from rfpkg.__main__ import main
    main()
