# What the VM tests of Cifra share on NixOS and Arch, for the NixOS test driver.
# It needs the functions of modules/session-lock/tests/vm.nix.
''
  STORE = "/home/fixture/.local/share/cifra"


  # A client of a locked keyring waits without an end.
  def check_secret():
      found = user("timeout 20 secret-tool lookup test one")
      assert found == "synthetic-value", found


  def check_cifra():
      with subtest("a wrong password opens nothing"):
          wait_for_lock()
          locker = machine.succeed(f"pgrep -u fixture -f '{LOCKER}'")
          machine.send_chars("wrong\n")
          wait_for_refusal()
          assert machine.succeed(f"pgrep -u fixture -f '{LOCKER}'") == locker
          machine.succeed(f"test -z \"$(ls -A {STORE})\"")

      with subtest("the right password opens the keyring"):
          unlock()
          # It fails while a line of the state needs a person.
          user("cifra status")
          machine.succeed(in_session('sh -c "printf synthetic-value | timeout 20 secret-tool store --label=test test one"'))
          check_secret()

      with subtest("the keyring follows a new login password, also after a restart"):
          answers = "synthetic\\nother-Synthetic-7\\nother-Synthetic-7\\n"
          machine.succeed(in_session(f'sh -c "printf \\"{answers}\\" | passwd"'))
          machine.shutdown()
          machine.start()
          machine.wait_for_unit("multi-user.target")
          wait_for_lock()
          unlock("other-Synthetic-7")
          user("cifra status")
          check_secret()
''
