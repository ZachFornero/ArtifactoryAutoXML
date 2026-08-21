import rest
import logging
import re

LOG = logging.getLogger(__name__)

def reorg_module(client, repo, mod, org, rev, dst_org, filtered_orgs=None):
    """
    Args:
        client (rest.Client)
        repo : (str) the repo key IE>>>>  ivy_lvd_firmware_library/ivy
        org : (str) the original organisation id like "com.ra.pcb.pftf"
        rev : (str) the module revision/version
        dst_org  : (str) the new organisation id
    """

    LOG.debug(f"Copy : /api/copy/{repo}/{org}/{mod}/{rev} to {repo}/{dst_org}/{mod}/{rev}")
    res = client.request(
        "POST",
        f"/api/copy/{repo}/{org}/{mod}/{rev}",
        query = {
            "to":  f"{repo}/{dst_org}/{mod}/{rev}",
            "dry" : 0
        }
    )

    LOG.debug(res.text)

    res = client.request(
        "GET",
        f"/{repo}/{dst_org}/{mod}/{rev}/ivys/ivy-{rev}.xml"
    )

    if res.text:
        # Rewrite only organization attributes so XML formatting and values such
        # as "->" in defaultconfmapping remain unchanged.
        def replace_attribute(match):
            value = match.group(2)
            if value != org or (filtered_orgs and value in filtered_orgs):
                return match.group(0)
            return f'{match.group(1)}="{dst_org}"'

        updated_xml = re.sub(
            r'\b(organisation|org)="([^"]*)"',
            replace_attribute,
            res.text,
        )
        if updated_xml != res.text:
            client.request(
                "PUT",
                f"/{repo}/{dst_org}/{mod}/{rev}/ivys/ivy-{rev}.xml",
                body=updated_xml
            )



if __name__ == "__main__":
    FORMAT = '%(asctime)-15s | %(name)-24s | %(levelname)-10s | %(message)s'
    logging.basicConfig(level=logging.DEBUG, format=FORMAT)
    LOG.debug("starting")
   
