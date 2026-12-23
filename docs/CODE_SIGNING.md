# Code signing policy

Free code signing for this project is provided by [SignPath.io](https://about.signpath.io), with a
certificate by [SignPath Foundation](https://signpath.org).

## What is signed

The Windows executable attached to each [release](https://github.com/sjmf/kvm-serial/releases)
is built from this repository by GitHub Actions and signed by SignPath Foundation, which is the
publisher Windows shows. Only that executable is signed. The macOS app is only ad-hoc signed, and
the Linux packages are not currently signed.

To check a download, open its **Properties** in Explorer: the **Digital Signatures** tab should
list SignPath Foundation.

## Team roles

- Committers and reviewers: [Samantha Finnigan](https://github.com/sjmf)
- Approvers: [Samantha Finnigan](https://github.com/sjmf)

Changes from other contributors are reviewed before they are merged, and every release signing
request is approved by hand. See [Building](BUILD.md#code-signing-status) for how signing runs
in CI.

## Privacy policy

This program does not transfer any information to other networked systems unless specifically
requested by the user or the person installing or operating it.

KVM Serial is by its nature designed to run entirely offline. The only network request that KVM
Serial makes is the optional update check, which you choose at first launch and can turn off. See
[Updates](UPDATES.md) for exactly what it sends.
