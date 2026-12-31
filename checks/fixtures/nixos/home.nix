# A machine home module that reads the machine and the account.
{ formaConfig, user, ... }:
{
  home.file."forma-identity".text = "${user.description}@${formaConfig.networking.hostname.name}\n";
}
